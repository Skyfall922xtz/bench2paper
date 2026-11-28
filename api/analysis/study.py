"""Infer replication from explicit identifiers and evaluate traceable contrasts."""

from collections import defaultdict
from dataclasses import dataclass
from math import factorial, isfinite
from statistics import mean
from typing import Literal
import warnings

import numpy as np
from scipy import stats
from scipy.optimize import least_squares

from contracts import Cell, Comparison, Decision, Design, Ingest, Replication, Stats

from .ingest import AnalysisError

StudyKind = Literal["plate", "ct", "dose"]
_GROUP_BASELINE = {"before", "baseline", "control", "untreated", "vehicle", "pre", "pre-treatment"}


@dataclass(slots=True)
class Study:
    kind: StudyKind
    design: Design
    labels: list[str]
    observations: list[dict[str, Cell]]
    units: dict[str, dict[str, float]]
    time_cells: dict[tuple[str, str, float], float]
    dose_cells: dict[float, list[float]]
    decisions: list[Decision]


def _ordered_labels(values: set[str]) -> list[str]:
    return sorted(values, key=lambda value: (value.casefold() not in _GROUP_BASELINE, value.casefold(), value))


def _require_two(values: set[str], name: str) -> list[str]:
    if len(values) != 2:
        raise AnalysisError(f"Expected exactly two {name} for the built-in contrast, found {len(values)}")
    return _ordered_labels(values)


def _number(row: dict[str, Cell], key: str) -> float:
    value = row[key]
    assert isinstance(value, float)
    return value


def _label(row: dict[str, Cell], key: str) -> str:
    value = row[key]
    assert isinstance(value, str)
    return value


def _plate(ingested: Ingest) -> Study:
    rows = ingested.rows
    labels = _require_two({_label(row, "Arm") for row in rows}, "plate arms")
    times = sorted({_number(row, "Time [h]") for row in rows})
    grouped: dict[tuple[str, str, float], list[float]] = defaultdict(list)
    for row in rows:
        key = (_label(row, "Arm"), _label(row, "Sample"), _number(row, "Time [h]"))
        grouped[key].append(_number(row, "Abs 450"))
    time_cells = {key: mean(values) for key, values in grouped.items()}
    units: dict[str, dict[str, float]] = {}
    for arm in labels:
        subjects = sorted({subject for group, subject, _ in time_cells if group == arm})
        if len(subjects) < 2:
            raise AnalysisError(f"Arm {arm!r} needs at least two sample identifiers")
        units[arm] = {}
        for subject in subjects:
            if any((arm, subject, time) not in time_cells for time in times):
                raise AnalysisError(f"Sample {subject!r} in {arm!r} is missing one or more time points")
            units[arm][subject] = mean(time_cells[arm, subject, time] for time in times)

    first, second = (set(units[label]) for label in labels)
    if first & second and first != second:
        raise AnalysisError("Arm sample IDs overlap only partly. Confirm pairing before comparing arms")
    paired = first == second
    count = len(first | second)
    unit = "biological sample"
    comparison = "Paired t-test" if paired else "Welch t-test"
    time_summary = f"{len(times)} time points" if len(times) != 1 else "one time point"
    design = Design(
        "Absorbance at 450 nm",
        {"Arm": labels, "Time (h)": times},
        Replication(unit, count, len(rows), paired),
        comparison,
        f"{len(rows)} well measurements across {time_summary}. {count} sample IDs supply analysis units. "
        "The comparison weights each observed time point equally within each sample.",
    )
    min_wells = min(map(len, grouped.values()))
    max_wells = max(map(len, grouped.values()))
    span = str(min_wells) if min_wells == max_wells else f"{min_wells}–{max_wells}"
    match = "paired across arms" if paired else "distinct across arms"
    decisions = [
        Decision("design", f"{ingested.filename}: identified {count} analysis units from sample IDs {match}.", 1.0),
        Decision("design", f"{ingested.filename}: found {span} wells per sample × arm × time cell.", 1.0),
    ]
    return Study("plate", design, labels, rows, units, time_cells, {}, decisions)


def _ct(ingested: Ingest, config: dict) -> Study:
    targets = sorted({_label(row, "Target") for row in ingested.rows})
    selected = config.get("target")
    if selected is not None and selected not in targets:
        raise AnalysisError("Configured Ct target was not present in the input")
    if selected is None:
        if len(targets) != 1:
            raise AnalysisError("Multiple Ct targets are present. Select one target in the job configuration")
        selected = targets[0]
    rows = [row for row in ingested.rows if row["Target"] == selected]
    labels = _require_two({_label(row, "Condition") for row in rows}, "Ct conditions")
    grouped: dict[tuple[str, str], list[float]] = defaultdict(list)
    for row in rows:
        key = (_label(row, "Condition"), _label(row, "Sample"))
        grouped[key].append(_number(row, "Ct"))
    units = {
        condition: {sample: mean(values) for (group, sample), values in sorted(grouped.items()) if group == condition}
        for condition in labels
    }
    subjects = set(units[labels[0]])
    if len(subjects) < 2 or subjects != set(units[labels[1]]):
        raise AnalysisError("The two conditions need at least two complete, exactly matched sample pairs")

    count = len(subjects)
    design = Design(
        "Ct",
        {"Condition": labels, "Target": [selected]},
        Replication("matched sample", count, len(rows), True),
        "Paired t-test",
        f"{count} sample IDs occur in both conditions for target {selected}. Repeated readings are averaged within each sample and condition.",
    )
    decisions = [
        Decision("design", f"{ingested.filename}: matched {count} samples by exact sample ID for target {selected}.", 1.0),
    ]
    return Study("ct", design, labels, rows, units, {}, {}, decisions)


def _dose(ingested: Ingest) -> Study:
    rows = ingested.rows
    grouped: dict[float, list[float]] = defaultdict(list)
    seen = set()
    for row in rows:
        well = _label(row, "well")
        dose = _number(row, "conc_uM")
        if well in seen:
            raise AnalysisError(f"Repeated dose-table position {well!r} makes the measurement grouping ambiguous")
        seen.add(well)
        grouped[dose].append(_number(row, "signal_au"))
    grouped = dict(sorted(grouped.items()))
    positive = sum(dose > 0 for dose in grouped)
    if positive < 4:
        raise AnalysisError("Dose analysis needs at least four distinct positive concentrations")

    count = len(grouped)
    control = " The zero-dose control remains in the plot and is excluded from the positive-dose model." if 0 in grouped else ""
    design = Design(
        "Signal",
        {"Concentration (µM)": list(grouped)},
        Replication("positive dose level", positive, len(rows)),
        "Exploratory Spearman rank correlation",
        f"{len(rows)} readings across {count} dose levels. Dose means are the analysis units. "
        "The export has no subject identifiers, so biological replication cannot be inferred." + control,
    )
    decisions = [
        Decision("design", f"{ingested.filename}: grouped readings into {count} concentration means. Biological replication is unknown.", 1.0),
    ]
    return Study("dose", design, [], rows, {}, {}, grouped, decisions)


def infer_design(ingested: Ingest, config: dict) -> Study:
    try:
        if ingested.adapter == "SoftMax workbook":
            return _plate(ingested)
        if ingested.adapter == "Paired Ct table":
            return _ct(ingested, config)
        return _dose(ingested)
    except AnalysisError as error:
        raise AnalysisError(f"{ingested.filename}: {error}") from error


def _finite(value: float) -> float | None:
    return float(value) if isfinite(value) else None


def _t_test(
    first: list[float],
    second: list[float],
    *,
    paired: bool,
    unit: str,
) -> Comparison:
    estimate = mean(second) - mean(first)
    if paired:
        differences = [y - x for x, y in zip(first, second, strict=True)]
        result = stats.ttest_1samp(differences, popmean=0)
        name, size = "Paired t-test", len(differences)
    else:
        result = stats.ttest_ind(second, first, equal_var=False)
        name, size = "Welch t-test", len(first) + len(second)
    interval = result.confidence_interval(0.95)
    ci = (float(interval.low), float(interval.high)) if all(map(isfinite, interval)) else None
    df = _finite(result.df)
    if df is not None and df.is_integer():
        df = int(df)
    statistic = _finite(result.statistic)
    p_value = _finite(result.pvalue) if statistic is not None else None
    return Comparison(name, statistic, p_value, size, unit, estimate, ci, df)


def compare(study: Study, filename: str) -> tuple[Stats, list[Decision]]:
    if study.kind == "dose":
        doses = [dose for dose in study.dose_cells if dose > 0]
        signals = [mean(study.dose_cells[dose]) for dose in doses]
        result = stats.spearmanr(doses, signals) if len(set(signals)) > 1 else None
        statistic = _finite(result.statistic) if result is not None else None
        p_value = _finite(result.pvalue) if result is not None else None
        unique = set(signals)
        ordered = sorted(unique)
        messages = [Decision("stats", f"{filename}: evaluated monotonic association across {len(doses)} positive dose means.", 1.0)]
        if len(unique) == len(signals) and (signals == ordered or signals == ordered[::-1]):
            statistic = 1.0 if signals == ordered else -1.0
            p_value = 2 / factorial(len(doses))
            method = "Untied ranks follow a perfect ordering. The exact two-sided permutation probability is 2/n!."
            if p_value == 0:
                method += " This value is below floating-point resolution."
            messages.append(Decision("stats", f"{filename}: used the exact two-sided rank probability for a perfect ordering.", 1.0))
        elif result is None:
            method = "Constant dose means make correlation undefined."
            messages.append(Decision("stats", f"{filename}: constant dose means leave the correlation p-value undefined."))
        else:
            method = "The Spearman p-value uses an asymptotic approximation and is reported as exploratory."
        notes = [
            method,
            "Dose means are equally weighted. Technical readings within a dose do not increase the test sample size.",
            "Sample identity, dose allocation and biological replication cannot be established from this export.",
        ]
        primary = Comparison(study.design.test_family, statistic, p_value, len(doses), "positive dose level")
        return Stats(primary, notes=notes), messages

    first, second = study.labels
    first_units, second_units = study.units[first], study.units[second]
    paired = study.design.replication.paired
    if paired:
        order = sorted(first_units)
        left, right = [first_units[unit] for unit in order], [second_units[unit] for unit in order]
    else:
        left, right = list(first_units.values()), list(second_units.values())
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Precision loss occurred", category=RuntimeWarning)
        primary = _t_test(left, right, paired=paired, unit=study.design.replication.unit)
        alt = None
        if study.kind == "plate" and len(study.observations) > len(left) + len(right):
            observations = {
                arm: [_number(row, "Abs 450") for row in study.observations if row["Arm"] == arm]
                for arm in study.labels
            }
            alt = _t_test(observations[first], observations[second], paired=False, unit="well reading")

    notes = [
        f"Contrast direction is {second} minus {first}. Confidence intervals are two-sided 95% intervals.",
        "The primary result uses equally weighted sample means. Small samples limit assumption checks.",
    ]
    if study.kind == "ct":
        notes.append("The comparison is on the Ct scale. A fold-change model requires a separate normalization design.")
    if alt is not None:
        notes.append("The well-level comparison ignores replicate nesting and repeated observations. It is displayed only to illustrate pseudoreplication.")
    if primary.p_value is None:
        notes.append("The primary test is undefined because variance or numerical precision is insufficient.")
    if alt is not None and alt.p_value is None:
        notes.append("The well-level comparison is undefined because variance or numerical precision is insufficient.")
    decisions = [
        Decision("stats", f"{filename}: ran a {primary.test.lower()} on {primary.n} {primary.unit} units.", 1.0),
    ]
    if alt is not None:
        decisions.append(Decision("stats", f"{filename}: ran an illustrative contrast treating {alt.n} well readings as independent.", 1.0))
    return Stats(primary, alt, notes), decisions


def dose_curve(dose: list[float], signals: list[float]) -> dict[str, list[float]] | None:
    """Fit a descriptive 4-parameter logistic curve on the log-dose scale."""
    if len(dose) < 5 or max(signals) == min(signals):
        return None
    x = np.log10(dose)
    y = np.asarray(signals)
    low, high = float(min(y)), float(max(y))
    amplitude = high - low
    span = max(float(x.max() - x.min()), 1.0)
    lower = [low - 2 * amplitude, low - 2 * amplitude, float(x.min()) - span, 0.1]
    upper = [high + 2 * amplitude, high + 2 * amplitude, float(x.max()) + span, 8.0]
    direction = [low, high] if signals[-1] >= signals[0] else [high, low]
    guess = [*direction, float(np.median(x)), 1.0]

    def model(parameters: np.ndarray, at: np.ndarray) -> np.ndarray:
        floor, ceiling, midpoint, slope = parameters
        transition = 1 / (1 + 10 ** np.clip((midpoint - at) * slope, -300.0, 300.0))
        return floor + (ceiling - floor) * transition

    fit = least_squares(lambda parameters: model(parameters, x) - y, guess, bounds=(lower, upper))
    if not fit.success or int(np.linalg.matrix_rank(fit.jac)) < 4:
        return None
    smooth = np.linspace(x.min(), x.max(), 192)
    return {"x": (10 ** smooth).tolist(), "y": model(fit.x, smooth).tolist(), "parameters": fit.x.tolist()}
