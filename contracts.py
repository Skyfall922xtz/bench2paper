"""Serializable types shared by the analysis pipeline, API and frontend."""

from dataclasses import dataclass, field
from typing import Literal

Stage = Literal["ingest", "schema", "design", "stats", "figure", "paper", "bundle"]
Status = Literal["pending", "running", "complete", "failed"]
Cell = str | int | float | bool | None

STAGES: tuple[Stage, ...] = ("ingest", "schema", "design", "stats", "figure", "paper", "bundle")
TEMPLATES = ("nature", "acs", "ieee")


@dataclass(slots=True)
class Decision:
    stage: Stage
    msg: str
    confidence: float | None = None


@dataclass(slots=True)
class Column:
    name: str
    role: str
    dtype: str
    unit: str | None = None
    confidence: float | None = None


@dataclass(slots=True)
class Ingest:
    filename: str
    adapter: str
    columns: list[Column]
    rows: list[dict[str, Cell]]
    raw_metadata: dict[str, list[str]] = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)


@dataclass(slots=True)
class Replication:
    unit: str
    independent_n: int
    observations: int
    paired: bool = False


@dataclass(slots=True)
class Design:
    outcome: str
    factors: dict[str, list[Cell]]
    replication: Replication
    test_family: str
    summary: str


@dataclass(slots=True)
class Comparison:
    test: str
    statistic: float | None
    p_value: float | None
    n: int
    unit: str
    estimate: float | None = None
    ci: tuple[float, float] | None = None
    df: int | float | None = None


@dataclass(slots=True)
class Stats:
    primary: Comparison
    alt: Comparison | None = None
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Figure:
    template: str
    title: str
    artifacts: dict[str, str]
    spec: dict[str, object]


@dataclass(slots=True)
class ComplianceCheck:
    rule: str
    passed: bool
    detail: str


@dataclass(slots=True)
class Report:
    methods: str
    results: str
    caption: str
    compliance: list[ComplianceCheck]


@dataclass(slots=True)
class Bundle:
    archive: str
    manifest: str
    input_sha256: str


@dataclass(slots=True)
class DatasetResult:
    filename: str
    row_count: int
    preview: list[dict[str, Cell]]
    columns: list[Column]
    design: Design
    stats: Stats
    figure: Figure
    report: Report
    bundle: Bundle


@dataclass(slots=True)
class JobResult:
    datasets: list[DatasetResult]
    decisions: list[Decision]
    template: str
    stage_timings_ms: dict[Stage, float]


@dataclass(slots=True)
class JobEvent:
    job_id: str
    stage: Stage
    status: Status
    msg: str
    confidence: float | None = None
