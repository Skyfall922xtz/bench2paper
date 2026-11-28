"""Bench2Paper — CANONICAL shared interface.

This is the single source of truth for every stream (ingest / schema / design /
stats / viz / narrative / prov / api / web). It supersedes the three provisional
forks (P1 plan-verbatim, P3 TRAE-B, P4 codex). See AGENTS.md for the rules.

Design principles (locked):
  * STDLIB-ONLY at import. No pandas / numpy / fastapi import here, so every
    layer (including the web frontend's codegen and the repro bundle) can depend
    on it safely. Heavy types live behind the layers, not in the contract.
  * SERIALIZABLE. Tabular data crosses the boundary as ``records`` (list of
    JSON-safe dicts), never as a pandas DataFrame. Consumers may rebuild a
    DataFrame locally; the contract never carries one.
  * CONTROLLED VOCABULARIES. Roles, stages, test families, chart kinds and
    templates are Literals so the design/stats selector and the figure chooser
    can branch on stable enums, not free strings.
  * PROVENANCE + CONFIDENCE everywhere. Every automated decision is logged with
    a confidence; every ingest carries its input hash and harvested metadata.
  * ADDITIVE-ONLY after freeze. Never remove/rename a published field. To change
    the interface, open a PR that updates this file AND AGENTS.md together.

Owner: P4 (integration). Reconciled and authored by PM. Round-trip helpers at
the bottom are used by the CLI, the cache, and reproduce.py.
"""
from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

# --------------------------------------------------------------------------- #
# Controlled vocabularies
# --------------------------------------------------------------------------- #
Stage = Literal["ingest", "schema", "design", "stats", "figure", "paper", "bundle"]
Status = Literal["pending", "running", "complete", "failed"]
Role = Literal["signal", "time", "dose", "well", "sample", "replicate", "factor", "block", "other"]
Container = Literal["csv", "tsv", "xlsx", "json", "hdf5"]
TestFamily = Literal[
    "t2", "paired_t", "wilcoxon", "anova", "kruskal", "anova2", "rm_anova", "mixedlm", "4pl", "spearman"
]
ChartKind = Literal["line", "box", "violin", "heatmap", "4pl", "paired"]
Template = Literal["nature", "acs", "ieee"]
Cell = str | int | float | bool | None

STAGES: tuple[Stage, ...] = ("ingest", "schema", "design", "stats", "figure", "paper", "bundle")
TEMPLATES: tuple[Template, ...] = ("nature", "acs", "ieee")


# --------------------------------------------------------------------------- #
# P1 — ingest & schema
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class Decision:
    """One logged inference/choice. ``what`` is the decision, ``why`` the reason."""

    stage: str
    what: str
    why: str
    confidence: float = 1.0
    alternatives: tuple[str, ...] = ()


@dataclass(slots=True)
class Column:
    """A typed, role-assigned column. ``unit`` is a pint symbol (e.g. mV, ms, µM)."""

    name: str
    role: Role
    unit: str | None
    dtype: str
    confidence: float


@dataclass(slots=True)
class AdapterValidation:
    adapter_id: str
    proposal_source: str
    confidence: float
    yaml: str
    checks: list[ComplianceCheck]


@dataclass(slots=True)
class Ingest:
    """Result of parsing one instrument file. Tabular data is serializable records."""

    path: str
    sha256: str
    container: Container
    adapter_id: str
    confidence: float
    raw_metadata: dict[str, str]
    columns: list[Column]
    records: list[dict[str, Cell]]
    decisions: list[Decision] = field(default_factory=list)
    adapter_validation: AdapterValidation | None = None

    @property
    def row_count(self) -> int:
        return len(self.records)


# --------------------------------------------------------------------------- #
# P2 — design inference & statistics
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class Replication:
    """Biological vs technical nesting (the pseudo-replication story)."""

    level: Literal["biological", "technical", "unknown"]
    subject_col: str | None
    technical_col: str | None
    n_bio: int
    n_tech: int
    nesting: str = ""


@dataclass(slots=True)
class Design:
    """Reconstructed experiment design."""

    factors: dict[str, list[str]]
    response: str
    response_unit: str | None
    time_col: str | None
    dose_col: str | None
    pairing: bool
    subject_col: str | None
    blocking: str | None
    replication: Replication
    test_family: TestFamily
    decisions: list[Decision] = field(default_factory=list)


@dataclass(slots=True)
class Comparison:
    """One pairwise post-hoc comparison (drives significance brackets)."""

    a: str
    b: str
    p: float
    p_adj: float
    test: str = ""
    significant: bool = False


@dataclass(slots=True)
class GroupSummary:
    """Per-group summary at the honest (biological) replicate level."""

    label: str
    n: int
    mean: float
    sem: float
    sd: float
    values: tuple[float, ...] = ()


@dataclass(slots=True)
class Timepoint:
    t: float
    groups: list[GroupSummary] = field(default_factory=list)


@dataclass(slots=True)
class PlateWell:
    well: str
    row: str
    col: int
    value: float
    role: str = "sample"  # sample | positive | negative | blank
    plate: str | None = None


@dataclass(slots=True)
class DosePoint:
    dose: float
    mean: float
    sem: float
    n: int
    values: tuple[float, ...] = ()


@dataclass(slots=True)
class FourPL:
    """y = bottom + (top-bottom)/(1+(ec50/x)^hill). ``cov`` is the 4x4 parameter
    covariance (bottom, top, ec50, hill) for a delta-method band; ``ec50_ci`` is
    the EC50 confidence interval. All values computed by the fitter, never typed."""

    bottom: float
    top: float
    ec50: float
    hill: float
    r2: float
    ec50_ci: tuple[float, float] = (0.0, 0.0)
    cov: tuple[tuple[float, ...], ...] = ()


@dataclass(slots=True)
class SelfTests:
    passed: int
    total: int


@dataclass(slots=True)
class Stats:
    """The honest statistical result plus everything viz/narrative need."""

    test: str
    statistic: float
    df: tuple[float, ...]
    p: float | None
    p_adj: float | None
    correction: str | None
    effect_name: str
    effect_size: float | None
    ci: tuple[float, float] | None
    assumptions: dict[str, bool | float]
    n_used: int
    alt: "Stats | None" = None  # naive pseudo-replicated result (well-level)
    notes: dict[str, str] = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)
    comparisons: list[Comparison] = field(default_factory=list)
    # Plotting payloads (subset populated per design family):
    groups: list[GroupSummary] = field(default_factory=list)
    timecourse: list[Timepoint] = field(default_factory=list)
    plate: list[PlateWell] = field(default_factory=list)
    dose_points: list[DosePoint] = field(default_factory=list)
    dose_fit: FourPL | None = None
    dose_unit: str | None = None
    qc: dict[str, float | None] = field(default_factory=dict)
    effects: dict[str, Stats] = field(default_factory=dict)
    self_tests: SelfTests | None = None


# --------------------------------------------------------------------------- #
# P3 — figures, paper, bundle
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class ComplianceCheck:
    rule: str
    passed: bool
    detail: str


@dataclass(slots=True)
class Figure:
    """``spec`` must be rich enough to re-render AND compliance-check without the
    original instrument file. ``buffer_sha256`` hashes the rendered pixels."""

    id: str
    kind: ChartKind
    template: Template
    width_mm: float
    height_mm: float
    dpi: int
    caption: str
    spec: dict[str, Any] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)  # format -> path
    buffer_sha256: str = ""


@dataclass(slots=True)
class Report:
    """Journal-voice text generated deterministically from Design + Stats."""

    methods: str
    results: str
    captions: list[str] = field(default_factory=list)
    compliance: list[ComplianceCheck] = field(default_factory=list)
    stats_notes: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Bundle:
    """Reproducibility bundle manifest."""

    archive: str
    reproduce_py: str
    requirements: str
    input_hashes: dict[str, str] = field(default_factory=dict)
    decision_log: list[Decision] = field(default_factory=list)
    figure_hashes: dict[str, str] = field(default_factory=dict)
    manifest: dict[str, Any] = field(default_factory=dict)
    manifest_path: str | None = None


# --------------------------------------------------------------------------- #
# P4 — aggregate job result + transport events
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class DatasetResult:
    """One input file's full analysis (the demo drops several files)."""

    filename: str
    row_count: int
    preview: list[dict[str, Cell]]
    columns: list[Column]
    design: Design
    stats: Stats
    figure: Figure
    report: Report
    bundle: Bundle
    ingest: Ingest | None = None
    figures: list[Figure] = field(default_factory=list)


@dataclass(slots=True)
class JobResult:
    datasets: list[DatasetResult]
    decisions: list[Decision]
    template: Template
    stage_timings_ms: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class JobEvent:
    job_id: str
    stage: Stage
    status: Status
    msg: str
    confidence: float | None = None


# --------------------------------------------------------------------------- #
# The orchestration seam. Every analysis engine implements this signature; the
# API selects one via BENCH2PAPER_RUNNER. Implementation lives in pipeline/,
# composing ingest -> schema -> design -> stats -> figure -> paper -> bundle.
# --------------------------------------------------------------------------- #
Emit = Callable[[Stage, Status, str, float | None], None]


class Runner(Protocol):
    def __call__(
        self,
        inputs: list[Path],
        config: dict[str, Any],
        template: str,
        output_dir: Path,
        emit: Emit | None = None,
    ) -> JobResult: ...


# --------------------------------------------------------------------------- #
# JSON round-trip helpers (stdlib only). Used by the CLI, cache, reproduce.py.
# --------------------------------------------------------------------------- #
def to_dict(obj: Any) -> Any:
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, set):
        return sorted(to_dict(v) for v in obj)
    if isinstance(obj, Path):
        return str(obj)
    return obj


def to_json(obj: Any, *, indent: int | None = 2) -> str:
    return json.dumps(to_dict(obj), indent=indent, ensure_ascii=False, sort_keys=True, allow_nan=False)


_REGISTRY: dict[str, type] = {
    "Decision": Decision, "Column": Column, "Ingest": Ingest, "AdapterValidation": AdapterValidation, "Replication": Replication,
    "Design": Design, "Comparison": Comparison, "GroupSummary": GroupSummary, "Timepoint": Timepoint,
    "PlateWell": PlateWell, "DosePoint": DosePoint, "FourPL": FourPL, "Stats": Stats, "SelfTests": SelfTests,
    "ComplianceCheck": ComplianceCheck, "Figure": Figure, "Report": Report, "Bundle": Bundle,
    "DatasetResult": DatasetResult, "JobResult": JobResult, "JobEvent": JobEvent,
}


def _coerce(hint: Any, value: Any) -> Any:
    if value is None:
        return None
    text = hint if isinstance(hint, str) else getattr(hint, "__name__", "")
    core = text.replace("typing.", "").strip()
    if core.startswith("list[") and core.endswith("]"):
        inner = core[5:-1].strip().strip("'\"").split(".")[-1]
        cls = _REGISTRY.get(inner)
        if cls is not None and isinstance(value, list):
            return [_construct(cls, v) for v in value]
        return value
    if core.startswith("tuple["):
        return tuple(value) if isinstance(value, (list, tuple)) else value
    if core == "dict[str, Stats]" and isinstance(value, dict):
        return {key: _construct(Stats, item) for key, item in value.items()}
    if core.startswith("dict["):
        return value
    for token in core.replace("|", " ").split():
        token = token.strip().strip("'\"").split(".")[-1]
        if token in _REGISTRY and isinstance(value, dict):
            return _construct(_REGISTRY[token], value)
    return value


def _construct(cls: type, data: Any) -> Any:
    if not dataclasses.is_dataclass(cls) or not isinstance(data, dict):
        return data
    hints = {f.name: f.type for f in dataclasses.fields(cls)}
    kwargs = {f.name: _coerce(hints[f.name], data[f.name]) for f in dataclasses.fields(cls) if f.name in data}
    return cls(**kwargs)


def from_dict(cls: type, data: dict[str, Any]) -> Any:
    return _construct(cls, data)


__all__ = [
    "Stage", "Status", "Role", "Container", "TestFamily", "ChartKind", "Template", "Cell",
    "STAGES", "TEMPLATES", "Decision", "Column", "Ingest", "AdapterValidation", "Replication", "Design", "Comparison",
    "GroupSummary", "Timepoint", "PlateWell", "DosePoint", "FourPL", "Stats", "SelfTests", "ComplianceCheck",
    "Figure", "Report", "Bundle", "DatasetResult", "JobResult", "JobEvent", "Emit", "Runner",
    "to_dict", "to_json", "from_dict",
]
