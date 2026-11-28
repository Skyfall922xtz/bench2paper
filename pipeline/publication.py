"""P4 adapter for P3 figures, compliance, paper, and provenance."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from importlib import import_module
from pathlib import Path
from re import fullmatch
from threading import Lock
from typing import TYPE_CHECKING

from contracts import Bundle, ChartKind, ComplianceCheck, Decision, Design, Figure, Report, Stats

if TYPE_CHECKING:
    from matplotlib.figure import Figure as MplFigure

_ROOT = Path(__file__).resolve().parents[1]

_PLOT_LOCK = Lock()
_FIGURE_FORMATS = {"png", "svg", "pdf", "tiff"}


class PublicationUnavailable(ValueError):
    """P3 could not be called through its published boundary."""


def _module(name: str):
    try:
        return import_module(name)
    except ModuleNotFoundError as error:
        if error.name in (name, name.split(".", 1)[0]):
            raise PublicationUnavailable(
                f"The publication stage needs the canonical P3 package ({name}). Ask the repository maintainer to integrate P3."
            ) from error
        raise PublicationUnavailable(f"P3 could not load {name} because dependency {error.name!r} is missing.") from error
    except ImportError as error:
        raise PublicationUnavailable(f"P3 could not import the installed {name} module: {error}") from error


@dataclass(slots=True)
class Publication:
    figures: list[Figure]
    compliance: list[ComplianceCheck]
    rendered: list[MplFigure] = field(default_factory=list, repr=False)


def _paths(files: dict[str, str], directory: Path, relative: str) -> dict[str, str]:
    if not isinstance(files, dict) or set(files) != _FIGURE_FORMATS:
        raise PublicationUnavailable("The P3 bundle must provide PNG, SVG, PDF, and TIFF for each figure.")
    paths = {}
    for extension, supplied in files.items():
        if not isinstance(supplied, str) or not supplied.strip():
            raise PublicationUnavailable(f"The P3 bundle returned an invalid {extension.upper()} path.")
        target = (directory / supplied).resolve()
        if not target.is_relative_to(directory) or not target.is_file() or target.stat().st_size == 0:
            raise PublicationUnavailable(f"The P3 bundle did not produce a usable {extension.upper()} artifact inside its output directory.")
        paths[extension] = (Path(relative) / "p3" / target.relative_to(directory)).as_posix()
    if len(set(paths.values())) != len(paths):
        raise PublicationUnavailable("The P3 bundle reused one artifact path for multiple figure formats.")
    return paths


class P3Stages:
    def render(self, stats: Stats, design: Design, template: str, output: Path, relative: str) -> Publication:
        themes = _module("viz.themes")
        renderers = _module("viz.renderers")
        checks = _module("qc.compliance")
        narrative = _module("narrative.templates")
        from matplotlib import rc_context

        plots: list[tuple[ChartKind, Stats]] = []
        if stats.timecourse:
            plots.append(("line", stats))
        if stats.dose_points and stats.dose_fit is not None:
            plots.append(("4pl", stats))
        if stats.groups:
            plots.append(("box", stats))
        if stats.plate:
            # Preserve the engine's plate associations. A heatmap is a single plate.
            plates = dict.fromkeys(well.plate for well in stats.plate)
            for plate in plates:
                wells = [well for well in stats.plate if well.plate == plate]
                plots.append(("heatmap", replace(stats, plate=wells)))
        if not plots:
            raise PublicationUnavailable("The statistics result supplies no plotting payload supported by P3.")

        theme = themes.get_theme(template)
        output.mkdir(parents=True, exist_ok=True)
        figures, compliance, handles = [], [], []
        with _PLOT_LOCK, rc_context():
            for index, (kind, plot_stats) in enumerate(plots, 1):
                figure_id = f"{relative}-figure-{index:02d}"
                try:
                    caption = narrative.figure_caption(kind, design, plot_stats, index)
                    figure, rendered = renderers.RENDERERS[kind](plot_stats, design, theme, figure_id=figure_id, caption=caption)
                except (AttributeError, KeyError, TypeError) as error:
                    raise PublicationUnavailable(f"P3 could not render the canonical {kind} result: {error}") from error
                if not isinstance(figure, Figure) or not isinstance(figure.spec, dict) or not figure.spec:
                    raise PublicationUnavailable("The P3 renderer did not return a canonical Figure with a reusable spec.")
                if figure.kind != kind or figure.spec.get("kind") != kind:
                    raise PublicationUnavailable(f"The P3 renderer must return {kind!r} in both the Figure and its render spec.")
                if kind == "heatmap" and plot_stats.plate[0].plate:
                    figure.spec.setdefault("title", f"Plate {plot_stats.plate[0].plate}")
                results = checks.check_figure(rendered, figure, theme)
                if not isinstance(results, list) or not results:
                    raise PublicationUnavailable("P3 must return figure compliance checks.")
                for result in results:
                    if (
                        not isinstance(result, tuple) or len(result) != 3
                        or not isinstance(result[0], str) or not result[0].strip()
                        or not isinstance(result[1], bool) or not isinstance(result[2], str)
                    ):
                        raise PublicationUnavailable("P3 must return (rule, passed, detail) figure compliance checks.")
                    rule, passed, detail = result
                    compliance.append(ComplianceCheck(f"{figure_id} · {rule}", passed, detail))
                figures.append(figure)
                handles.append(rendered)
        return Publication(figures, compliance, handles)

    def write_report(self, design: Design, stats: Stats, publication: Publication) -> Report:
        narrative = _module("narrative.templates")
        try:
            report = narrative.build_report(design, stats, publication.figures)
        except (AttributeError, KeyError, TypeError) as error:
            raise PublicationUnavailable(f"P3 could not write the canonical report: {error}") from error
        if not isinstance(report, Report) or not all((report.methods, report.results, report.captions)):
            raise PublicationUnavailable("The P3 narrative did not return methods, results, and canonical figure captions.")
        report.compliance = publication.compliance
        return report

    def build_bundle(
        self, design: Design, stats: Stats, publication: Publication, report: Report,
        input_hashes: dict[str, str], decisions: list[Decision], template: str,
        output: Path, relative: str,
    ) -> Bundle:
        """Let P3 rerender each spec, export its artifacts, and verify its receipt."""
        provenance = _module("prov.bundle")
        builder = getattr(provenance, "build_bundle", None)
        if not callable(builder):
            raise PublicationUnavailable("The P3 prov.bundle module must expose build_bundle.")
        themes = _module("viz.themes")
        from matplotlib import rc_context

        directory = (output / "p3").resolve()
        ids = {figure.id for figure in publication.figures}
        if not ids or len(ids) != len(publication.figures) or len(publication.rendered) != len(ids):
            raise PublicationUnavailable("P3 needs one rendered figure per unique figure ID before building the bundle.")
        # Isolate receipt mutations until all hashes and paths have been verified.
        figures = [replace(figure, files={}, buffer_sha256="") for figure in publication.figures]
        with _PLOT_LOCK, rc_context():
            try:
                checks = [(item.rule, item.passed, item.detail) for item in publication.compliance]
                receipt = builder(
                    directory, list(zip(figures, publication.rendered, strict=True)),
                    design, stats, report, checks, input_hashes, decisions, themes.get_theme(template), _ROOT,
                )
            except (AttributeError, KeyError, TypeError) as error:
                raise PublicationUnavailable(f"P3 could not build a bundle from the canonical contracts: {error}") from error
            finally:
                for rendered in publication.rendered:
                    rendered.clear()
                publication.rendered.clear()

        if not isinstance(receipt, Bundle) or not isinstance(receipt.manifest, dict) or not receipt.manifest:
            raise PublicationUnavailable("The P3 provenance builder must return a canonical Bundle with a manifest.")
        if receipt.input_hashes != input_hashes:
            raise PublicationUnavailable("The P3 bundle input checksums differ from the canonical ingest checksums.")
        if not isinstance(receipt.figure_hashes, dict) or set(receipt.figure_hashes) != ids:
            raise PublicationUnavailable("The P3 bundle must report a pixel checksum for each canonical figure ID.")

        artifacts = []
        paths_in_use = set()
        for figure in figures:
            digest = receipt.figure_hashes[figure.id]
            if not isinstance(digest, str) or not fullmatch(r"[0-9a-f]{64}", digest):
                raise PublicationUnavailable(f"The P3 bundle returned an invalid pixel checksum for {figure.id}.")
            if figure.buffer_sha256 and figure.buffer_sha256 != digest:
                raise PublicationUnavailable(f"The P3 figure pixel checksum conflicts with its bundle receipt for {figure.id}.")
            paths = _paths(figure.files, directory, relative)
            if paths_in_use.intersection(paths.values()):
                raise PublicationUnavailable("The P3 bundle reused one artifact path for multiple figures.")
            paths_in_use.update(paths.values())
            artifacts.append((paths, digest))
        for figure, (paths, digest) in zip(publication.figures, artifacts, strict=True):
            figure.files, figure.buffer_sha256 = paths, digest
        return receipt
