"""Load and validate the P2 design and statistics stages for the production runner."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from importlib import import_module
from inspect import signature
from typing import Any, Literal, TypeVar, get_args

from contracts import (
    Comparison, Decision, Design, DosePoint, FourPL, GroupSummary, Ingest,
    PlateWell, Replication, Stats, TestFamily, Timepoint, to_json,
)

_P2Stage = Literal["design", "stats"]
_Result = TypeVar("_Result", Design, Stats)
_DEFAULT_DESIGN = "design.infer:infer_design"
_DEFAULT_STATS = "stats.selector:select_test"
_PSEUDOREPLICATION = "stats.selector:pseudoreplication_comparison"
_TEST_FAMILIES = frozenset(get_args(TestFamily))


class P2Error(ValueError):
    """A P2 initialization or contract failure visible to the job transport."""

    def __init__(self, stage: _P2Stage, reference: str, detail: str):
        self.stage = stage
        self.reference = reference
        super().__init__(f"P2 {stage} stage ({reference}): {detail}")


class P2Unavailable(P2Error):
    """The selected P2 module or callable is absent."""


@dataclass(frozen=True, slots=True)
class P2Stages:
    """Use server-selected entry points that consume and emit canonical objects.

    Design callables accept `(ingest, config)`. Stats callables accept
    `(ingest, design, config)`. The job config is passed through as data.
    """

    design_reference: str = _DEFAULT_DESIGN
    stats_reference: str = _DEFAULT_STATS

    @classmethod
    def from_env(cls) -> P2Stages:
        return cls(
            os.environ.get("BENCH2PAPER_P2_DESIGN") or _DEFAULT_DESIGN,
            os.environ.get("BENCH2PAPER_P2_STATS") or _DEFAULT_STATS,
        )

    def combined(self) -> Callable | None:
        """Discover the canonical ingest-level engine on the published P2 branch."""
        if (self.design_reference, self.stats_reference) != (_DEFAULT_DESIGN, _DEFAULT_STATS):
            return None
        try:
            return _load("stats", "stats.engine:analyze_ingest")
        except P2Unavailable:
            return None

    def run_combined(self, engine: Callable, ingest: Ingest, config: dict[str, Any]) -> tuple[Design, Stats]:
        reference = "stats.engine:analyze_ingest"
        options: dict[str, Any] = {"endpoint": config.get("endpoint")}
        if config.get("signal") is not None:
            signal = _select_signal(ingest, config)
            try:
                signature(engine).bind(ingest, **options, signal=signal)
            except TypeError:
                # Older P2 engines pick the sole signal from the schema. Keep
                # the records and original ingest unchanged for the other stages.
                ingest = replace(ingest, columns=[
                    replace(column, role="other")
                    if column.role == "signal" and column.name != signal else column
                    for column in ingest.columns
                ])
            else:
                options["signal"] = signal
        try:
            result = engine(ingest, **options)
        except TypeError as error:
            raise P2Error("stats", reference, f"the implementation failed the canonical handoff: {error}") from error
        if not isinstance(result, tuple) or len(result) != 2 or not isinstance(result[0], Design) or not isinstance(result[1], Stats):
            raise P2Error("stats", reference, "the callable must return (Design, Stats).")
        design, stats = result
        problem = _design_problem(design) or _stats_problem(stats)
        if problem:
            raise P2Error("stats", reference, problem)
        try:
            to_json(result, indent=None)
        except (TypeError, ValueError, RecursionError) as error:
            raise P2Error("stats", reference, "result contains non-serializable data or non-finite numbers.") from error
        return design, stats

    def infer(self, ingest: Ingest, config: dict[str, Any]) -> Design:
        if not isinstance(ingest, Ingest):
            raise P2Error("design", self.design_reference, "expected canonical Ingest input.")
        if self.design_reference == _DEFAULT_DESIGN:
            target = _load("design", self.design_reference)
            frame, signal = _frame(ingest, config)
            return _invoke("design", self.design_reference, Design, frame, ingest.columns, signal, target=target)
        return _invoke("design", self.design_reference, Design, ingest, config)

    def analyze(self, ingest: Ingest, design: Design, config: dict[str, Any]) -> Stats:
        if not isinstance(ingest, Ingest) or not isinstance(design, Design):
            raise P2Error("stats", self.stats_reference, "expected canonical Ingest and Design inputs.")
        if self.stats_reference == _DEFAULT_STATS:
            reference = _PSEUDOREPLICATION if design.test_family == "mixedlm" and len(design.factors) == 1 else self.stats_reference
            target = _load("stats", reference)
            frame, signal = _frame(ingest, config)
            return _invoke("stats", reference, Stats, frame, design, signal, target=target)
        return _invoke("stats", self.stats_reference, Stats, ingest, design, config)


def _frame(ingest: Ingest, config: dict[str, Any]):
    from pandas import DataFrame

    signal = _select_signal(ingest, config)
    return DataFrame.from_records(ingest.records), signal


def _select_signal(ingest: Ingest, config: dict[str, Any]) -> str:
    signals = [column.name for column in ingest.columns if column.role == "signal"]
    signal = config.get("signal")
    if signal is None:
        if len(signals) != 1:
            raise ValueError(f"{ingest.path}: choose a signal column from {signals} in the job configuration.")
        signal = signals[0]
    if not isinstance(signal, str) or signal not in signals:
        raise ValueError(f"{ingest.path}: the configured signal must be one of {signals}.")
    return signal


def _load(stage: _P2Stage, reference: str) -> Callable[..., object]:
    module_name, separator, attribute = reference.partition(":")
    if not separator or not attribute.isidentifier() or not all(part.isidentifier() for part in module_name.split(".")):
        raise P2Error(stage, reference, "configure an entry point as module:callable.")

    try:
        module = import_module(module_name)
    except ModuleNotFoundError as error:
        missing = error.name
        if missing and (module_name == missing or module_name.startswith(f"{missing}.")):
            raise P2Unavailable(stage, reference, "implementation is absent from this checkout.") from error
        raise P2Error(stage, reference, f"the installed module could not import dependency {missing!r}.") from error
    except ImportError as error:
        raise P2Error(stage, reference, "the installed module could not be imported.") from error

    target = getattr(module, attribute, None)
    if not callable(target):
        raise P2Unavailable(stage, reference, "the module does not expose the configured callable.")
    return target


def _invoke(
    stage: _P2Stage, reference: str, expected: type[_Result], *arguments: Any, target: Callable | None = None,
) -> _Result:
    native = target is not None
    target = target or _load(stage, reference)
    try:
        signature(target).bind(*arguments)
    except (TypeError, ValueError) as error:
        if native:
            parameters = "(frame, columns, signal)" if stage == "design" else "(frame, design, signal)"
        else:
            parameters = "(ingest, config)" if stage == "design" else "(ingest, design, config)"
        raise P2Error(stage, reference, f"the callable must accept {parameters}.") from error

    try:
        result = target(*arguments)
    except TypeError as error:
        if native:
            raise P2Error(stage, reference, f"the implementation failed the canonical handoff: {error}") from error
        raise
    if not isinstance(result, expected):
        raise P2Error(stage, reference, f"the callable must return canonical {expected.__name__}.")
    problem = _design_problem(result) if isinstance(result, Design) else _stats_problem(result)
    if problem is not None:
        raise P2Error(stage, reference, problem)
    try:
        to_json(result, indent=None)
    except (TypeError, ValueError, RecursionError) as error:
        raise P2Error(stage, reference, "result contains non-serializable data or non-finite numbers.") from error
    return result


def _is_list_of(values: object, kind: type) -> bool:
    return isinstance(values, list) and all(isinstance(value, kind) for value in values)


def _design_problem(design: Design) -> str | None:
    if not isinstance(design.replication, Replication) or not _is_list_of(design.decisions, Decision):
        return "design must carry canonical Replication and Decision values."
    if not isinstance(design.test_family, str) or design.test_family not in _TEST_FAMILIES:
        return "design returned an unsupported test family."
    return None


def _probability(value: object) -> bool:
    return type(value) in (int, float) and 0 <= value <= 1


def _stats_problem(stats: Stats) -> str | None:
    if type(stats.n_used) is not int or stats.n_used < 0:
        return "stats.n_used must be a nonnegative integer."
    if any(value is not None and not _probability(value) for value in (stats.p, stats.p_adj)):
        return "stats probabilities must be between zero and one."
    payload_types = (
        ("decisions", Decision), ("comparisons", Comparison), ("groups", GroupSummary),
        ("timecourse", Timepoint), ("plate", PlateWell), ("dose_points", DosePoint),
    )
    for field, kind in payload_types:
        if not _is_list_of(getattr(stats, field), kind):
            return f"stats.{field} must contain canonical {kind.__name__} values."
    if any(not _probability(pair.p) or not _probability(pair.p_adj) for pair in stats.comparisons):
        return "pairwise probabilities must be between zero and one."
    if any(not _is_list_of(timepoint.groups, GroupSummary) for timepoint in stats.timecourse):
        return "timepoint.groups must contain canonical GroupSummary values."
    if stats.alt is not None and not isinstance(stats.alt, Stats):
        return "stats.alt must be a canonical Stats result."
    if stats.dose_fit is not None and not isinstance(stats.dose_fit, FourPL):
        return "stats.dose_fit must be a canonical FourPL result."
    return None
