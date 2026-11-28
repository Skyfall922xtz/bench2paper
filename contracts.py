"""Frozen shared interface for bench2paper.

BOOTSTRAP NOTICE (P3 / TRAE-B)
------------------------------
P4 owns ``contracts.py`` and is scheduled to commit the canonical dataclasses
to ``main`` first.  At the time P3 started, no ``contracts.py`` existed on any
branch, so this provisional version was bootstrapped here to unblock the figure
engine.  It is inferred verbatim-in-spirit from the four task cards
(``tasks/p1-ingest.md`` ... ``tasks/p4-app.md``).

Rules of engagement:
  * ADDITIVE-ONLY.  Never remove or rename a field once published.
  * When P4 lands the canonical contract, reconcile by *adding* any missing
    fields here; do not fork a second interface.
  * Stdlib only -- this module must import with zero third-party deps so every
    stream (ingest / stats / viz / app) can depend on it safely.

Dataclasses by owner:
  P1: Ingest, Column, Decision
  P2: Design, Replication, Stats (+ plotting summaries)
  P3: Figure, Report, Bundle
  P4: JobResult (aggregate)
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "Decision",
    "Column",
    "Ingest",
    "Replication",
    "Design",
    "Comparison",
    "GroupSummary",
    "Timepoint",
    "PlateWell",
    "DosePoint",
    "FourPL",
    "Stats",
    "Figure",
    "Report",
    "Bundle",
    "JobResult",
    "to_dict",
    "to_json",
    "from_dict",
]


# --------------------------------------------------------------------------- #
# P1 -- ingest & schema
# --------------------------------------------------------------------------- #
@dataclass
class Decision:
    """One logged inference/choice. Every automated decision carries confidence."""

    stage: str
    choice: str
    reason: str
    confidence: float = 1.0
    alternatives: tuple[str, ...] = ()


@dataclass
class Column:
    """A typed, role-assigned column produced by ingest."""

    name: str
    role: str  # subject | time | response | factor | technical_id | well | dose | ...
    unit: str | None = None
    confidence: float = 1.0
    dtype: str = "float64"


@dataclass
class Ingest:
    """Result of parsing one instrument file."""

    source: str
    adapter: str
    columns: list[Column] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    raw_metadata: dict[str, str] = field(default_factory=dict)
    decisions: list[Decision] = field(default_factory=list)
    sha256: str = ""


# --------------------------------------------------------------------------- #
# P2 -- design inference & statistics
# --------------------------------------------------------------------------- #
@dataclass
class Replication:
    """Biological vs technical nesting (the pseudo-replication story)."""

    biological: str  # factor name, e.g. "mouse"
    technical: str | None = None  # e.g. "well"
    n_biological: int = 0
    n_technical: int = 1
    nesting: str = ""  # human description, e.g. "wells nested in mice"


@dataclass
class Design:
    """Reconstructed experiment design."""

    factors: dict[str, list[str]] = field(default_factory=dict)
    response: str = "response"
    response_unit: str | None = None
    time_factor: str | None = None
    time_unit: str | None = None
    paired: bool = False
    subject_id: str | None = None
    blocking: str | None = None
    replication: Replication = field(default_factory=lambda: Replication(biological="subject"))
    test_family: str = ""
    decisions: list[Decision] = field(default_factory=list)


@dataclass
class Comparison:
    """One pairwise post-hoc comparison (drives significance brackets)."""

    a: str
    b: str
    p: float
    p_adj: float
    test: str = ""
    significant: bool = False


@dataclass
class GroupSummary:
    """Per-group summary at the *honest* (biological) replicate level."""

    label: str
    n: int
    mean: float
    sem: float
    sd: float
    values: tuple[float, ...] = ()  # biological-replicate means, for overlaid points


@dataclass
class Timepoint:
    """One timepoint of a time course, with a summary per group."""

    t: float
    groups: list[GroupSummary] = field(default_factory=list)


@dataclass
class PlateWell:
    """One well of a plate, for the z-scored heatmap."""

    well: str
    row: str
    col: int
    value: float
    role: str = "sample"  # sample | positive | negative | blank


@dataclass
class DosePoint:
    """One dose level of a dose-response, summarized across replicates."""

    dose: float
    mean: float
    sem: float
    n: int
    values: tuple[float, ...] = ()


@dataclass
class FourPL:
    """Four-parameter logistic fit: y = bottom + (top-bottom)/(1+(ec50/x)^hill).

    ``cov`` is the 4x4 parameter covariance (bottom, top, ec50, hill) used by the
    renderer to draw a delta-method confidence band.  ``ec50_ci`` is the profile
    CI for EC50.  All values are computed by the fitter, never typed.
    """

    bottom: float
    top: float
    ec50: float
    hill: float
    r2: float
    ec50_ci: tuple[float, float] = (0.0, 0.0)
    cov: tuple[tuple[float, ...], ...] = ()


@dataclass
class Stats:
    """The honest statistical result plus everything P3 needs to render/write."""

    test: str = ""
    statistic: float = 0.0
    df: tuple[float, ...] = ()
    p: float = 1.0
    effect_size: float = 0.0
    effect_name: str = ""
    ci: tuple[float, float] = (0.0, 0.0)
    assumptions: dict[str, bool] = field(default_factory=dict)
    correction: str | None = None
    comparisons: list[Comparison] = field(default_factory=list)
    alt: "Stats | None" = None  # naive pseudo-replicated result (well-level)
    notes: dict[str, str] = field(default_factory=dict)  # hand-off facts for templates
    decisions: list[Decision] = field(default_factory=list)
    # Plotting payloads (any subset may be populated depending on design family):
    groups: list[GroupSummary] = field(default_factory=list)
    timecourse: list[Timepoint] = field(default_factory=list)
    plate: list[PlateWell] = field(default_factory=list)
    dose_points: list[DosePoint] = field(default_factory=list)
    dose_fit: FourPL | None = None
    dose_unit: str | None = None


# --------------------------------------------------------------------------- #
# P3 -- figures, paper, bundle
# --------------------------------------------------------------------------- #
@dataclass
class Figure:
    """A rendered figure. ``spec`` must be rich enough to re-render AND to
    compliance-check without the original instrument file."""

    id: str
    kind: str  # timecourse | groups | heatmap | dose_response
    template: str  # nature | acs | ieee
    width_mm: float
    height_mm: float
    dpi: int
    caption: str
    spec: dict[str, Any] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)  # format -> path
    buffer_sha256: str = ""  # hash of the rendered pixel buffer (not the file)


@dataclass
class Report:
    """Journal-voice text generated deterministically from Design + Stats."""

    methods: str = ""
    results: str = ""
    captions: list[str] = field(default_factory=list)
    stats_notes: dict[str, str] = field(default_factory=dict)


@dataclass
class Bundle:
    """Reproducibility bundle manifest."""

    dir: str
    reproduce_py: str
    requirements: str
    input_hashes: dict[str, str] = field(default_factory=dict)
    decision_log: list[Decision] = field(default_factory=list)
    figure_hashes: dict[str, str] = field(default_factory=dict)  # figure id -> buffer sha256
    manifest: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# P4 -- aggregate job result
# --------------------------------------------------------------------------- #
@dataclass
class JobResult:
    """Everything the app shows across its tabs."""

    design: Design
    stats: Stats
    ingest: Ingest | None = None
    figures: list[Figure] = field(default_factory=list)
    report: Report = field(default_factory=Report)
    compliance: list[tuple[str, bool, str]] = field(default_factory=list)
    bundle: Bundle | None = None


# --------------------------------------------------------------------------- #
# JSON round-trip helpers (stdlib only).  Used by the CLI, reproduce.py, cache.
# --------------------------------------------------------------------------- #
def to_dict(obj: Any) -> Any:
    """Recursively convert dataclasses / tuples / sets into JSON-safe structures."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, set):
        return sorted(to_dict(v) for v in obj)
    return obj


def to_json(obj: Any, *, indent: int | None = 2) -> str:
    return json.dumps(to_dict(obj), indent=indent, ensure_ascii=False, sort_keys=True)


def _construct(cls: type, data: Any) -> Any:
    """Best-effort reconstruction of a dataclass from a plain dict."""
    if not dataclasses.is_dataclass(cls) or not isinstance(data, dict):
        return data
    kwargs: dict[str, Any] = {}
    type_hints = {f.name: f.type for f in dataclasses.fields(cls)}
    for f in dataclasses.fields(cls):
        if f.name not in data:
            continue
        kwargs[f.name] = _coerce(type_hints[f.name], data[f.name])
    return cls(**kwargs)


# Map of string type hints -> concrete classes for the fields we round-trip.
_REGISTRY: dict[str, type] = {
    "Decision": Decision,
    "Column": Column,
    "Ingest": Ingest,
    "Replication": Replication,
    "Design": Design,
    "Comparison": Comparison,
    "GroupSummary": GroupSummary,
    "Timepoint": Timepoint,
    "PlateWell": PlateWell,
    "DosePoint": DosePoint,
    "FourPL": FourPL,
    "Stats": Stats,
    "Figure": Figure,
    "Report": Report,
    "Bundle": Bundle,
    "JobResult": JobResult,
}


def _coerce(hint: Any, value: Any) -> Any:
    """Resolve a (possibly stringified) annotation and rebuild nested dataclasses."""
    if value is None:
        return None
    text = hint if isinstance(hint, str) else getattr(hint, "__name__", "")
    # Strip Optional / forward-ref quotes / module prefixes.
    core = text.replace("typing.", "").strip()
    # list[X]
    if core.startswith("list[") and core.endswith("]"):
        inner = core[5:-1].strip().strip("'\"")
        cls = _REGISTRY.get(inner.split(".")[-1])
        if cls is not None and isinstance(value, list):
            return [_construct(cls, v) for v in value]
        return value
    # tuple[X, ...] -> keep as tuple of coerced scalars
    if core.startswith("tuple["):
        return tuple(value) if isinstance(value, (list, tuple)) else value
    # dict[...] -> recurse values generically
    if core.startswith("dict["):
        return value
    # Optional forward ref to a dataclass (e.g. "Stats | None")
    for token in core.replace("|", " ").split():
        token = token.strip().strip("'\"").split(".")[-1]
        if token in _REGISTRY and isinstance(value, dict):
            return _construct(_REGISTRY[token], value)
    return value


def from_dict(cls: type, data: dict[str, Any]) -> Any:
    """Rebuild a dataclass instance (with nested dataclasses) from a dict."""
    return _construct(cls, data)