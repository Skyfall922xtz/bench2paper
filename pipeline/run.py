"""Compose the canonical P1–P3 stages behind the P4 runner protocol."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from tempfile import TemporaryDirectory
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from zipfile import BadZipFile, ZipFile

from contracts import (
    AdapterValidation, ComplianceCheck, DatasetResult, Decision, Design, Emit, Ingest, JobResult, Stage, Stats, TEMPLATES, from_dict,
)
from ingest import file_sha256, ingest_file
from ingest.errors import IngestError
from ingest.registry import default_registry
from ingest.validator import validate_spec
from ingest.yaml_adapter import YamlAdapter, dump_yaml, spec_from_yaml

from .adapter_inputs import ARCHIVED_RECIPE, COMPANION, EXAMPLE, HOLDOUT
from .bundle import write_bundle
from .errors import SchemaClarificationRequired
from .p2_boundary import P2Stages
from .publication import P3Stages

_ROOT = Path(__file__).resolve().parents[1]
_STAGE_COPY = {
    "ingest": "Read instrument exports with P1",
    "schema": "Record column roles, units, and provenance",
    "design": "Prepare the design inputs for P2",
    "stats": "Evaluate the statistical design with P2",
    "figure": "Render journal figures with P3",
    "paper": "Generate manuscript text with P3",
    "bundle": "Archive inputs, provenance, and reproducible code",
}


def _bounded_workbook(source: Path) -> None:
    with source.open("rb") as stream:
        if stream.read(4) != b"PK\x03\x04":
            return
    # Bound expanded XLSX input before the canonical adapter reads workbook XML.
    try:
        with ZipFile(source) as archive:
            members = archive.infolist()
            if len(members) > 2_000 or sum(member.file_size for member in members) > 128 * 1024 * 1024:
                raise ValueError("The workbook exceeds the expanded upload limit.")
            if any(member.file_size > 32 * 1024 * 1024 for member in members):
                raise ValueError("An expanded workbook part exceeds 32 MiB.")
    except BadZipFile as error:
        raise ValueError("The workbook archive could not be opened.") from error


def _validate_recipe(spec: dict, training: list[Path], holdout: Path, source: str) -> dict:
    report = validate_spec(spec, list(map(str, training)), str(holdout))
    if not report.passed:
        checks = "; ".join(
            f"{rule} [{'pass' if passed else 'fail'}]: {detail}" for rule, passed, detail in report.checks
        )
        raise ValueError(f"The {source} adapter failed held-out validation (confidence {report.confidence:.2f}): {checks}")
    return {"passed": report.passed, "confidence": report.confidence, "checks": report.checks}


def _demo_adapter(training: list[Path], holdout: Path) -> dict:
    archived = _ROOT / ARCHIVED_RECIPE
    if archived.is_file():
        spec = spec_from_yaml(archived.read_text(encoding="utf-8"))
        validation = _validate_recipe(spec, training, holdout, "archived")
        return {
            "adapter_id": spec["adapter"],
            "spec": spec,
            "source": "archive",
            "validation": validation,
            "decisions": [{
                "stage": "ingest", "what": "Restored archived ingestion adapter",
                "why": "The archived recipe passed held-out validation again", "confidence": validation["confidence"],
            }],
        }
    env = os.environ.copy()
    env["PYTHONPATH"] = str(_ROOT)
    env["PYTHONIOENCODING"] = "utf-8"
    if env.get("BENCH2PAPER_ENABLE_SYNTH_LLM") != "1":
        env.pop("OPENAI_API_KEY", None)
        env.pop("B2P_LLM_API_KEY", None)
    # The canonical CLI writes a registry relative to its working directory.
    # Keep each job's proposal and cache out of the source checkout.
    with TemporaryDirectory(prefix="bench2paper-synthesis-") as work:
        try:
            process = subprocess.run(
                [sys.executable, "-m", "pipeline.cli", "synth", *map(str, training), "--holdout", str(holdout)],
                cwd=work, env=env, capture_output=True, encoding="utf-8", timeout=120,
            )
        except subprocess.TimeoutExpired as error:
            raise ValueError("P1 timed out while validating the demo adapter.") from error
        if process.returncode != 0:
            detail = process.stderr.strip() or process.stdout.strip() or f"exit status {process.returncode}"
            raise ValueError(f"P1 could not validate the synthesized demo adapter on the held-out file: {detail}")
        result = json.loads(process.stdout)
    # Revalidate the serialized recipe that the reproducibility archive will use.
    result["spec"] = spec_from_yaml(dump_yaml(result["spec"]))
    result["validation"] = _validate_recipe(result["spec"], training, holdout, "serialized")
    return result


def _read_source(path: Path):
    archived = (_ROOT / ARCHIVED_RECIPE).is_file()
    prototype = _ROOT / ("input" if archived else "data") / EXAMPLE
    registry = default_registry()
    synthesis = None
    try:
        _bounded_workbook(path)
        if path.name == EXAMPLE and prototype.is_file() and file_sha256(path) == file_sha256(prototype):
            # The archived training example is the same verified input being analyzed.
            training = [path.resolve() if archived else prototype, _ROOT / COMPANION]
            synthesis = _demo_adapter(training, _ROOT / HOLDOUT)
            registry.register(YamlAdapter(synthesis["spec"]))
        ingested = ingest_file(path, registry=registry)
        if synthesis is not None:
            if ingested.adapter_id != synthesis["adapter_id"]:
                raise ValueError("P1 validated a demo adapter that did not recognize the canonical demo upload.")
            validation = synthesis["validation"]
            ingested.adapter_validation = AdapterValidation(
                synthesis["adapter_id"], synthesis["source"], validation["confidence"],
                dump_yaml(synthesis["spec"]), [ComplianceCheck(*check) for check in validation["checks"]],
            )
            ingested.decisions = [
                *[from_dict(Decision, entry) for entry in synthesis["decisions"]], *ingested.decisions,
            ]
        return replace(ingested, path=path.name)
    except (IngestError, ValueError) as error:
        raise ValueError(f"{path.name}: {error}") from error


def _analysis_config(ingested, config: dict) -> dict:
    if "endpoint" in config or ingested.path != "plate_run_07.xlsx":
        return config
    canonical = _ROOT / "data" / ingested.path
    if canonical.is_file() and ingested.sha256 == file_sha256(canonical):
        return {**config, "endpoint": 24}
    return config


def _run_p2(stages, engine, ingested, config):
    if ingested.adapter_id != "qpcr_csv_v1":
        return stages.run_combined(engine, ingested, config)

    # Each target is a different assay. Pass each stratum to P2 so its design
    # selector can use the sample pairing within that target.
    targets = sorted({str(row["Target"]) for row in ingested.records if row.get("Target") is not None})
    selected = config.get("target", targets[0] if targets else None)
    if selected not in targets:
        raise ValueError(f"{ingested.path}: choose a Ct target from {targets}.")
    columns = [replace(column, role="other") if column.name == "Target" else column for column in ingested.columns]
    results = {}
    for target in [selected, *(name for name in targets if name != selected)]:
        partition = replace(ingested, columns=columns, records=[row for row in ingested.records if row.get("Target") == target])
        results[target] = stages.run_combined(engine, partition, config)
    design, stats = results[selected]
    return replace(design, decisions=[*design.decisions, Decision(
        "design", f"Ct overview target: {selected}",
        "P2 analyzed each recorded target separately with its own matched samples", 1.0,
    )]), replace(stats, effects={
        **stats.effects, **{f"Target {name}": pair[1] for name, pair in results.items() if name != selected},
    })


def _check_schema(data: Ingest) -> None:
    if not data.columns or not data.records:
        raise ValueError(f"{data.path}: P1 did not return a populated schema and data.")
    if data.adapter_id == "generic_v1":
        question = next((entry.what[5:] for entry in data.decisions if entry.what.startswith("ask: ")), None)
        if question:
            column = next((item.name for item in data.columns
                           if question == f"confirm role/unit of column {item.name!r}"), None)
            if column is not None:
                raise SchemaClarificationRequired(data.path, column)
            raise ValueError(f"{data.path}: {question}.")


def analyze_source(path: Path, config: dict) -> tuple[Ingest, Design, Stats]:
    """Analyze a single instrument export through the production ingest and P2 boundaries."""
    data = _read_source(path)
    _check_schema(data)
    stages = P2Stages.from_env()
    combined = stages.combined()
    options = _analysis_config(data, config)
    if combined is not None:
        design, stats = _run_p2(stages, combined, data, options)
    else:
        design = stages.infer(data, config)
        stats = stages.analyze(data, design, options)
    return data, design, stats


def run_pipeline(inputs: list[Path], config: dict, template: str, output_dir: Path, emit: Emit | None = None) -> JobResult:
    if not inputs:
        raise ValueError("Provide at least one instrument export.")
    if template not in TEMPLATES:
        raise ValueError("Select the Nature, ACS, or IEEE preset.")
    output_dir.mkdir(parents=True, exist_ok=True)
    timings: dict[str, float] = {}
    decisions: list[Decision] = []
    datasets: list[DatasetResult] = []
    design_engine = P2Stages.from_env()
    publication_engine = P3Stages()

    def record(entries: list[Decision], stage: Stage, event_stage: Stage | None = None) -> None:
        for item in entries:
            # P1 logs sniffer and container decisions before canonical schema analysis.
            decision = replace(item, stage=stage)
            decisions.append(decision)
            if emit is not None:
                emit(event_stage or stage, "running", f"{decision.what}. {decision.why}".strip(), decision.confidence)

    @contextmanager
    def executing(stage: Stage):
        if emit is not None:
            emit(stage, "running", _STAGE_COPY[stage], None)
        started = perf_counter()
        yield
        timings[stage] = round((perf_counter() - started) * 1000, 3)
        if emit is not None:
            emit(stage, "complete", f"{_STAGE_COPY[stage]} complete", None)

    with executing("ingest"):
        ingested = []
        for path in inputs:
            data = _read_source(path)
            ingested.append(data)
            record([entry for entry in data.decisions if entry.stage not in ("schema", "design")], "ingest")

    with executing("schema"):
        for data in ingested:
            record([entry for entry in data.decisions if entry.stage == "schema"], "schema")
            if data.adapter_validation is not None:
                record([
                    Decision("schema", f"Held-out {item.rule}: {'pass' if item.passed else 'review'}",
                             item.detail, data.adapter_validation.confidence)
                    for item in data.adapter_validation.checks
                ], "schema")
            _check_schema(data)

    with executing("design"):
        combined = design_engine.combined()
        designs = []
        for data in ingested:
            record([entry for entry in data.decisions if entry.stage == "design"], "design")
            if combined is None:
                design = design_engine.infer(data, config)
                designs.append(design)
                record(design.decisions, "design")
            else:
                record([Decision("design", f"{data.path}: validated input for P2",
                                 "The published engine infers the design and tests in one call", data.confidence)], "design")

    dataset_configs = [_analysis_config(data, config) for data in ingested]
    with executing("stats"):
        statistics = []
        if combined is None:
            for data, design, options in zip(ingested, designs, dataset_configs, strict=True):
                stats = design_engine.analyze(data, design, options)
                statistics.append(stats)
                record(stats.decisions, "stats")
        else:
            for data, options in zip(ingested, dataset_configs, strict=True):
                if options is not config:
                    record([Decision("stats", "Canonical plate uses the 24 h endpoint",
                                     "The frozen demo specifies the endpoint contrast", 1.0)], "stats")
                design, stats = _run_p2(design_engine, combined, data, options)
                designs.append(design)
                statistics.append(stats)
                record(design.decisions, "design", event_stage="stats")
                record(stats.decisions, "stats")

    segments = [f"dataset-{index:02d}" for index in range(1, len(inputs) + 1)]
    with executing("figure"):
        publications = []
        for data, design, stats, segment in zip(ingested, designs, statistics, segments, strict=True):
            published = publication_engine.render(stats, design, template, output_dir / segment, segment)
            publications.append(published)
            record([Decision("figure", f"{data.path}: rendered {len(published.figures)} figure(s)", f"P3 used the {template} journal preset", 1.0)], "figure")

    with executing("paper"):
        reports = []
        for data, design, stats, published in zip(ingested, designs, statistics, publications, strict=True):
            reports.append(publication_engine.write_report(design, stats, published))
            record([Decision("paper", f"{data.path}: generated methods and results", "P3 rendered paper text from the canonical statistics and figure captions", 1.0)], "paper")

    with executing("bundle"):
        receipts = [Decision("bundle", f"{data.path}: archived the analysis", "Includes the original input, decisions, stage code, and figure pixel hashes", 1.0) for data in ingested]
        full_log = [*decisions, *receipts]
        for path, data, design, stats, published, report, segment, receipt, options in zip(
            inputs, ingested, designs, statistics, publications, reports, segments, receipts, dataset_configs, strict=True,
        ):
            publication_receipt = publication_engine.build_bundle(
                design, stats, published, report, {data.path: data.sha256},
                full_log, template, output_dir / segment, segment,
            )
            bundle = write_bundle(
                path, data, design, stats, published.figures, report, options, template,
                full_log, output_dir, segment, publication_receipt,
            )
            record([receipt], "bundle")
            datasets.append(DatasetResult(
                data.path, data.row_count, data.records[:20], data.columns, design,
                stats, published.figures[0], report, bundle, data, published.figures,
            ))

    return JobResult(datasets, decisions, template, timings)
