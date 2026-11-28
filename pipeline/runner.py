"""Option A integration seam (P3 side).

P4's job runner is pluggable via ``BENCH2PAPER_RUNNER`` (default
``api.analysis:run_pipeline``) and calls::

    run_pipeline(inputs: list[Path], config: dict, template: str,
                 output_dir: Path, emit=None) -> JobResult

This module exposes a P3 implementation with that exact call signature, so P4
can select ``pipeline.runner:run_pipeline`` (and bump
``BENCH2PAPER_RUNNER_REVISION``) to route rendering through P3's
``viz`` / ``narrative`` / ``prov`` engine -- without P3 editing any P4 file.

Ownership (recorded per PM review, Option A): P3 owns ``viz/``, ``narrative/``,
``prov/``, ``qc/compliance.py``; P4 owns ``api/``, ``web/`` and the canonical
``contracts.py``.  The ``JobResult`` returned here uses P3's provisional
contract; it reconciles with P4's multi-dataset canonical contract once P4
lands the merged module (PM offered to author it).  No P4 files are touched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from contracts import Design, JobResult, Stats, from_dict
from pipeline.figure import hashes_for, run_figure
from viz.themes import get_theme

Emit = Callable[[str, str, str, float | None], None]
REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_sources(inputs: list[Path], config: dict):
    fixture = config.get("fixture")
    if fixture:
        from tests.fixtures import stats_fixture as F

        if fixture == "plate":
            return [F.build_plate()], [F.HERE / "stats_plate.json"]
        if fixture == "dose":
            return [F.build_dose()], [F.HERE / "stats_dose.json"]
        return [F.build_plate(), F.build_dose()], [
            F.HERE / "stats_plate.json", F.HERE / "stats_dose.json"
        ]
    sources, paths = [], []
    for p in inputs:
        p = Path(p)
        if p.suffix.lower() == ".json":
            data = json.loads(p.read_text(encoding="utf-8"))
            sources.append((from_dict(Design, data["design"]), from_dict(Stats, data["stats"])))
            paths.append(p)
        else:
            raise NotImplementedError(
                f"instrument parsing for {p.name} requires P1/P2 (ingest/design/stats); "
                f"pass config={{'fixture': 'demo'}} or Stats JSON inputs meanwhile"
            )
    return sources, paths


def run_pipeline(inputs: list[Path], config: dict, template: str,
                 output_dir: Path, emit: Emit | None = None) -> JobResult:
    """P3 figure engine entry point matching P4's runner seam signature."""
    config = config or {}
    output_dir = Path(output_dir)

    def _emit(stage: str, status: str, msg: str, conf: float | None = None):
        if emit is not None:
            emit(stage, status, msg, conf)

    _emit("figure", "running", "rendering journal figures", 1.0)
    sources, input_paths = _load_sources(list(inputs), config)
    theme = get_theme(template)
    summary = run_figure(sources, theme, output_dir, hashes_for(input_paths), REPO_ROOT)

    _emit("compliance", "done" if summary["compliance_pass"] else "failed",
          f"{len(summary['compliance'])} rules checked", 1.0)
    _emit("narrative", "done", "methods/caption/results generated (no LLM)", 1.0)
    _emit("bundle", "done", f"reproducibility bundle at {summary['bundle_dir']}", 1.0)

    return JobResult(
        design=sources[0][0],
        stats=sources[0][1],
        ingest=None,  # P1 ingest not on this branch yet
        figures=summary["_figures"],
        report=summary["_report"],
        compliance=summary["_compliance"],
        bundle=summary["_bundle"],
    )