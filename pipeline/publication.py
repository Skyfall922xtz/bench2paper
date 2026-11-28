"""P4 adapter for the P3 public figure, compliance, and paper entry points."""

from __future__ import annotations

from dataclasses import dataclass, replace
from importlib import import_module
from pathlib import Path
from threading import Lock

from contracts import ChartKind, ComplianceCheck, Design, Figure, Report, Stats

_PLOT_LOCK = Lock()
_FIGURE_FORMATS = {"png", "svg", "pdf", "tiff"}
_KIND: dict[str, ChartKind] = {"timecourse": "line", "groups": "box", "heatmap": "heatmap", "dose_response": "4pl"}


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
        raise


@dataclass(slots=True)
class Publication:
    figures: list[Figure]
    compliance: list[ComplianceCheck]


class P3Stages:
    def render(self, stats: Stats, design: Design, template: str, output: Path, relative: str) -> Publication:
        themes = _module("viz.themes")
        renderers = _module("viz.renderers")
        exporter = _module("viz.export")
        checks = _module("qc.compliance")
        narrative = _module("narrative.templates")
        from matplotlib import rc_context

        plots: list[tuple[str, Stats]] = []
        if stats.timecourse:
            plots.append(("timecourse", stats))
        if stats.dose_points and stats.dose_fit is not None:
            plots.append(("dose_response", stats))
        if stats.groups:
            plots.append(("groups", stats))
        if stats.plate:
            # Preserve the engine's plate associations. A heatmap is a single plate.
            plates = dict.fromkeys(well.plate for well in stats.plate)
            for plate in plates:
                wells = [well for well in stats.plate if well.plate == plate]
                plots.append(("heatmap", replace(stats, plate=wells)))
        if not plots:
            raise PublicationUnavailable("The statistics result supplies no plotting payload supported by P3.")

        theme = themes.get_theme(template)
        figures, compliance = [], []
        with _PLOT_LOCK, rc_context():
            for index, (kind, plot_stats) in enumerate(plots, 1):
                figure_id = f"{relative}-figure-{index:02d}"
                try:
                    caption = narrative.figure_caption(kind, design, plot_stats, index)
                    figure, rendered = renderers.RENDERERS[kind](plot_stats, design, theme, figure_id=figure_id, caption=caption)
                except (AttributeError, TypeError) as error:
                    raise PublicationUnavailable(f"P3 could not render the canonical {kind} result: {error}") from error
                if not isinstance(figure, Figure) or not figure.spec:
                    raise PublicationUnavailable("The P3 renderer did not return a canonical Figure with a reusable spec.")
                if kind == "heatmap" and plot_stats.plate[0].plate:
                    figure.spec.setdefault("title", f"Plate {plot_stats.plate[0].plate}")
                paths = exporter.export_figure(rendered, output, figure_id, theme, dpi=figure.dpi)
                if set(paths) != _FIGURE_FORMATS:
                    raise PublicationUnavailable("The P3 renderer must export PNG, SVG, PDF, and TIFF.")
                figure.files = {
                    extension: str(Path(relative) / Path(path).resolve().relative_to(output.resolve()))
                    for extension, path in paths.items()
                }
                figure.files = {extension: Path(path).as_posix() for extension, path in figure.files.items()}
                figure.buffer_sha256 = exporter.buffer_hash(rendered, dpi=figure.dpi)
                results = checks.check_figure(rendered, figure, theme)
                compliance.extend(ComplianceCheck(f"{figure_id} · {rule}", bool(passed), detail) for rule, passed, detail in results)
                if figure.kind == kind:
                    figure.kind = _KIND[kind]
                figures.append(figure)
                rendered.clear()
        return Publication(figures, compliance)

    def write_report(self, design: Design, stats: Stats, publication: Publication) -> Report:
        narrative = _module("narrative.templates")
        report = narrative.build_report(design, stats, publication.figures)
        if not isinstance(report, Report) or not all((report.methods, report.results, report.captions)):
            raise PublicationUnavailable("The P3 narrative did not return methods, results, and canonical figure captions.")
        report.compliance = publication.compliance
        return report
