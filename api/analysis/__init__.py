"""Deterministic built-in pipeline for the supported instrument exports."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from time import perf_counter

from contracts import Decision, DatasetResult, JobResult, Stage, Status, TEMPLATES

from .bundle import write_bundle
from .figure import render_figure
from .ingest import AnalysisError, read_input
from .report import make_report
from .study import compare, infer_design

Emit = Callable[[Stage, Status, str, float | None], None]

_MESSAGES: dict[Stage, tuple[str, str]] = {
    "ingest": ("Reading instrument exports.", "Input files read."),
    "schema": ("Identifying columns and units.", "Column roles and units recorded."),
    "design": ("Resolving factors and replication.", "Experimental design resolved."),
    "stats": ("Running the selected comparisons.", "Statistical comparisons complete."),
    "figure": ("Rendering journal figure exports.", "Journal figure exports ready."),
    "paper": ("Writing methods, results, caption, and preset checks.", "Draft text and figure checks ready."),
    "bundle": ("Packaging inputs, figures, and reproduction code.", "Reproducibility archives ready."),
}


def run_pipeline(
    inputs: list[Path], config: dict, template: str, output_dir: Path, emit: Emit | None = None
) -> JobResult:
    if not inputs:
        raise AnalysisError("Provide at least one instrument export")
    if template not in TEMPLATES:
        raise AnalysisError("Select the Nature, ACS, or IEEE figure template")
    if "target" in config and config["target"] is not None and not isinstance(config["target"], str):
        raise AnalysisError("The Ct target must be a string")
    output_dir.mkdir(parents=True, exist_ok=True)
    relative = [f"dataset-{index:02d}" for index, _ in enumerate(inputs, 1)]
    decisions: list[Decision] = []
    timings: dict[Stage, float] = {}

    def record(entries: list[Decision]) -> None:
        for decision in entries:
            if emit is not None:
                emit(decision.stage, "running", decision.msg, decision.confidence)
            decisions.append(decision)

    @contextmanager
    def executing(stage: Stage) -> Iterator[None]:
        start, complete = _MESSAGES[stage]
        if emit is not None:
            emit(stage, "running", start, None)
        started = perf_counter()
        yield
        timings[stage] = round((perf_counter() - started) * 1000, 3)
        if emit is not None:
            emit(stage, "complete", complete, None)

    with executing("ingest"):
        inputs_read = []
        for path in inputs:
            ingested = read_input(path)
            inputs_read.append(ingested)
            record([entry for entry in ingested.decisions if entry.stage == "ingest"])

    with executing("schema"):
        for ingested in inputs_read:
            record([entry for entry in ingested.decisions if entry.stage == "schema"])

    with executing("design"):
        studies = []
        for ingested in inputs_read:
            study = infer_design(ingested, config)
            studies.append(study)
            record(study.decisions)

    with executing("stats"):
        comparisons = []
        for ingested, study in zip(inputs_read, studies, strict=True):
            stats, entries = compare(study, ingested.filename)
            comparisons.append(stats)
            record(entries)

    with executing("figure"):
        figures, checks = [], []
        for ingested, study, stats, segment in zip(inputs_read, studies, comparisons, relative, strict=True):
            figure, compliance, entries = render_figure(study, stats, ingested.filename, template, output_dir / segment, segment)
            figures.append(figure)
            checks.append(compliance)
            record(entries)

    with executing("paper"):
        reports = []
        for ingested, study, stats, figure, compliance in zip(inputs_read, studies, comparisons, figures, checks, strict=True):
            report, entry = make_report(study, stats, figure, compliance, ingested.filename)
            reports.append(report)
            record([entry])

    with executing("bundle"):
        datasets = []
        entries = [
            Decision("bundle", f"{ingested.filename}: packaged the original input, analysis code and figure verification hashes.", 1.0)
            for ingested in inputs_read
        ]
        full_log = [*decisions, *entries]
        for source, ingested, study, stats, figure, report, segment, entry in zip(
            inputs, inputs_read, studies, comparisons, figures, reports, relative, entries, strict=True,
        ):
            bundle = write_bundle(source, ingested, study, stats, figure, report, config, full_log, output_dir / segment, segment)
            record([entry])
            datasets.append(DatasetResult(
                ingested.filename, len(ingested.rows), ingested.rows[:20], ingested.columns,
                study.design, stats, figure, report, bundle,
            ))

    return JobResult(datasets, decisions, template, timings)
