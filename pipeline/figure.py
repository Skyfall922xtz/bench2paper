"""Figure pipeline orchestration (P3 figure stage).

``run_figure`` turns one or more (Design, Stats) sources into the full P3
deliverable: four-format figures, compliance JSON, methods/results text, and a
reproducibility bundle whose ``reproduce.py`` verifies pixel-buffer hashes.

This composes only P3-owned layers (viz / narrative / prov / qc).  Full
ingest->stats orchestration is P4's ``pipeline/run.py``; P3 exposes this figure
stage for the ``figure`` CLI and for P4's runner to call.
"""

from __future__ import annotations

import json
from pathlib import Path

from matplotlib.figure import Figure as MplFigure

from contracts import ComplianceCheck, Decision, Design, Figure, Report, Stats, to_dict
from narrative.templates import figure_caption, methods_paragraph, results_draft
from prov.bundle import build_bundle
from qc.compliance import all_passed, check_figure, to_jsonable
from viz import renderers as R
from viz.export import export_figure, file_sha256
from viz.themes import Theme

# Canonical ChartKind render order; a figure is produced only when data exists.
_ORDER = ("line", "box", "heatmap", "4pl")


def _has_data(kind: str, stats: Stats) -> bool:
    return {
        "line": bool(stats.timecourse),
        "box": bool(stats.groups),
        "heatmap": bool(stats.plate),
        "4pl": bool(stats.dose_points and stats.dose_fit),
    }[kind]


def render_set(design: Design, stats: Stats, theme: Theme,
               start_index: int = 1) -> list[tuple[Figure, MplFigure]]:
    out: list[tuple[Figure, MplFigure]] = []
    idx = start_index
    for kind in _ORDER:
        if not _has_data(kind, stats):
            continue
        caption = figure_caption(kind, design, stats, idx)
        figure, mf = R.RENDERERS[kind](design=design, stats=stats, theme=theme,
                                       figure_id=f"fig{idx}_{kind}", caption=caption)
        out.append((figure, mf))
        idx += 1
    return out


def run_figure(
    sources: list[tuple[Design, Stats]],
    theme: Theme,
    out_dir: str | Path,
    input_hashes: dict[str, str],
    repo_root: str | Path,
) -> dict:
    if not sources:
        raise ValueError("run_figure requires at least one (Design, Stats) source")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(exist_ok=True)

    figures: list[tuple[Figure, MplFigure]] = []
    idx = 1
    for dataset, (design, stats) in enumerate(sources):
        rendered = render_set(design, stats, theme, start_index=idx)
        for figure, _ in rendered:
            figure.spec["dataset"] = dataset  # which input produced this figure
        figures.extend(rendered)
        idx += len(rendered)

    compliance: list[tuple[str, bool, str]] = []
    for figure, mf in figures:
        # Export first so compliance audits the artifact that is actually written.
        figure.files = export_figure(mf, fig_dir, figure.id, theme, dpi=figure.dpi)
        for rule, passed, detail in check_figure(mf, figure, theme):
            compliance.append((f"{figure.id}:{rule}", passed, detail))

    methods = " ".join(methods_paragraph(d, s) for d, s in sources)
    results = " ".join(results_draft(d, s) for d, s in sources)
    # Every dataset's hand-off notes, namespaced when more than one was rendered.
    notes = {(f"dataset{i}:{k}" if len(sources) > 1 else k): v
             for i, (_, s) in enumerate(sources) for k, v in s.notes.items()}
    report = Report(methods=methods, results=results,
                    captions=[f.caption for f, _ in figures],
                    compliance=[ComplianceCheck(rule=r, passed=p, detail=d)
                                for r, p, d in compliance],
                    stats_notes=notes)

    decisions: list[Decision] = []
    for design, stats in sources:
        decisions.extend(design.decisions)
        decisions.extend(stats.decisions)
        if stats.alt is not None:
            decisions.extend(stats.alt.decisions)

    bundle = build_bundle(
        out_dir / "bundle", figures, sources[0][0], sources[0][1], report,
        compliance, input_hashes, decisions, theme, repo_root, sources=sources,
    )

    (out_dir / "compliance.json").write_text(
        json.dumps(to_jsonable(compliance), indent=2), encoding="utf-8"
    )
    (out_dir / "methods.txt").write_text(methods + "\n", encoding="utf-8")
    (out_dir / "results.txt").write_text(results + "\n", encoding="utf-8")
    (out_dir / "report.json").write_text(
        json.dumps(to_dict(report), indent=2, sort_keys=True), encoding="utf-8"
    )

    return {
        "figures": [f.id for f, _ in figures],
        "figure_files": {f.id: f.files for f, _ in figures},
        "compliance_pass": all_passed(compliance),
        "compliance": to_jsonable(compliance),
        "bundle_dir": bundle.archive,
        "reproduce_py": bundle.reproduce_py,
        "methods": methods,
        "out_dir": str(out_dir),
        "_figures": [f for f, _ in figures],
        "_report": report,
        "_bundle": bundle,
        "_compliance": compliance,
    }


def hashes_for(paths: list[str | Path]) -> dict[str, str]:
    return {str(p): file_sha256(p) for p in paths if Path(p).exists()}


def source_from_instrument(path: str | Path) -> tuple[Design, Stats]:
    """Canonical vertical slice for one instrument file: P1 ``ingest_file`` ->
    P2 ``analyze_ingest`` -> ``(Design, Stats)``.  P3 computes no statistics of
    its own, so this path and the app's runner report the same honest numbers.

    Raises ``ValueError`` when ingest yields no signal column; ingest errors
    propagate (the CLI maps them to exit code 2).
    """
    from dataclasses import replace

    from ingest import ingest_file
    from pipeline.run import _analysis_config
    from stats.engine import analyze_ingest

    path = Path(path)
    ing = ingest_file(path)
    if not any(c.role == "signal" for c in ing.columns):
        raise ValueError(f"{path.name}: ingest yielded no signal column")
    # P4's canonical analysis options (e.g. the plate endpoint).
    options = _analysis_config(replace(ing, path=path.name), {})
    return analyze_ingest(ing, endpoint=options.get("endpoint"))