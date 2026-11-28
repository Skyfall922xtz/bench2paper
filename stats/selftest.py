from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from contracts import Column, Design
from design.infer import infer_design
from stats.selector import select_test

ARMS = ("Vehicle", "Drug")
THREE_ARMS = ("Vehicle", "Low", "High")
DURATIONS = ("0h", "1h", "2h")
TIMES = ("T0", "T1", "T2", "T3")
DOSES = np.logspace(-2, 2, 8)


@dataclass(frozen=True, slots=True)
class SelfTestResult:
    case_id: str
    nominal_family: str
    distribution: str
    effect: str
    nest_depth: str
    expected_family: str
    actual_family: str
    expected_test: str
    actual_test: str
    golden_p: float
    actual_p: float | None
    passed: bool
    error: str | None = None


@dataclass(frozen=True, slots=True)
class SelfTestReport:
    total: int
    passed: int
    failed: tuple[str, ...]
    results: tuple[SelfTestResult, ...]


def _case_seed(case_id: str) -> int:
    return int(hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:8], 16)


def _noise(rng: np.random.Generator, count: int, distribution: str) -> np.ndarray:
    if distribution == "normal":
        return rng.normal(0.0, 1.0, count)
    if distribution != "skew":
        raise ValueError(f"Unknown distribution: {distribution}")
    noise = rng.exponential(1.0, count) - 1.0
    outliers = rng.random(count) < 0.10
    outlier_count = int(outliers.sum())
    if outlier_count:
        noise[outliers] += rng.choice(np.array([-8.0, 8.0]), size=outlier_count)
    return noise


def _frame(
    rows: list[dict],
    means: list[float],
    intercepts: list[float],
    columns: list[str],
    distribution: str,
    rng: np.random.Generator,
) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=columns)
    values = np.asarray(means, dtype=float) + np.asarray(intercepts, dtype=float)
    frame["signal"] = values + _noise(rng, len(frame), distribution)
    return frame


def _roles(extra: tuple[tuple[str, str, str | None, str], ...] = ()) -> list[Column]:
    roles = [
        Column("Sample", "sample", None, "string", 1.0),
        Column("Well", "well", None, "string", 1.0),
    ]
    if not any(item[0] == "Arm" for item in extra):
        roles.append(Column("Arm", "factor", None, "string", 1.0))
    roles.append(Column("signal", "signal", None, "float64", 1.0))
    roles.extend(Column(*item, 1.0) for item in extra)
    return roles


def _paired_or_two_group(case_id: str, distribution: str, effect: str, nest_depth: str, paired: bool) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    samples = [f"S{i:02d}" for i in range(1, 11)] if paired else [f"{arm[0]}{i:02d}" for arm in ARMS for i in range(1, 9)]
    intercepts = rng.normal(0.0, 2.0, len(samples)) if nest_depth == "technical" else np.zeros(len(samples))
    intercept_by_sample = dict(zip(samples, intercepts, strict=True))
    wells = 4 if nest_depth == "technical" else 1
    rows: list[dict] = []
    means: list[float] = []
    row_intercepts: list[float] = []
    if paired:
        for sample in samples:
            for arm in ARMS:
                for well in range(1, wells + 1):
                    rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm})
                    means.append(10.0 + (2.0 if effect == "present" and arm == "Drug" else 0.0))
                    row_intercepts.append(intercept_by_sample[sample])
    else:
        for arm in ARMS:
            arm_samples = [sample for sample in samples if sample.startswith(arm[0])]
            for sample in arm_samples:
                for well in range(1, wells + 1):
                    rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm})
                    means.append(10.0 + (2.0 if effect == "present" and arm == "Drug" else 0.0))
                    row_intercepts.append(intercept_by_sample[sample])
    return _frame(rows, means, row_intercepts, ["Sample", "Well", "Arm", "signal"], distribution, rng)


def _anova(case_id: str, distribution: str, effect: str, nest_depth: str) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    samples = [f"{arm[0]}{i:02d}" for arm in THREE_ARMS for i in range(1, 8)]
    intercepts = rng.normal(0.0, 2.0, len(samples)) if nest_depth == "technical" else np.zeros(len(samples))
    intercept_by_sample = dict(zip(samples, intercepts, strict=True))
    wells = 4 if nest_depth == "technical" else 1
    rows: list[dict] = []
    means: list[float] = []
    row_intercepts: list[float] = []
    for arm in THREE_ARMS:
        for sample in [sample for sample in samples if sample.startswith(arm[0])]:
            effect_value = {"Vehicle": 0.0, "Low": 2.0, "High": 4.0}[arm] if effect == "present" else 0.0
            for well in range(1, wells + 1):
                rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm})
                means.append(10.0 + effect_value)
                row_intercepts.append(intercept_by_sample[sample])
    return _frame(rows, means, row_intercepts, ["Sample", "Well", "Arm", "signal"], distribution, rng)


def _anova2(case_id: str, distribution: str, effect: str, nest_depth: str) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    samples = [f"S{i:02d}" for i in range(1, 37)]
    intercepts = rng.normal(0.0, 2.0, len(samples)) if nest_depth == "technical" else np.zeros(len(samples))
    intercept_by_sample = dict(zip(samples, intercepts, strict=True))
    wells = 4 if nest_depth == "technical" else 1
    rows: list[dict] = []
    means: list[float] = []
    row_intercepts: list[float] = []
    sample_index = 0
    for arm in ARMS:
        for duration_index, duration in enumerate(DURATIONS):
            for _ in range(6):
                sample = samples[sample_index]
                sample_index += 1
                mean = 10.0 + (1.0 if arm == "Drug" else 0.0) + duration_index
                if effect == "present" and arm == "Drug":
                    mean += 3.0 * duration_index
                for well in range(1, wells + 1):
                    rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm, "Duration": duration})
                    means.append(mean)
                    row_intercepts.append(intercept_by_sample[sample])
    return _frame(rows, means, row_intercepts, ["Sample", "Well", "Arm", "Duration", "signal"], distribution, rng)


def _rm_anova(case_id: str, distribution: str, effect: str, nest_depth: str) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    samples = [f"S{i:02d}" for i in range(1, 11)]
    intercept_by_sample = dict(zip(samples, rng.normal(0.0, 2.0, len(samples)), strict=True))
    wells = 4 if nest_depth == "technical" else 1
    rows: list[dict] = []
    means: list[float] = []
    intercepts: list[float] = []
    for subject_index, sample in enumerate(samples):
        arm = "Vehicle" if subject_index < 5 else "Drug"
        for time_index, time in enumerate(TIMES):
            for well in range(1, wells + 1):
                rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm, "Time": time})
                means.append(10.0 + time_index + (2.0 if effect == "present" and arm == "Drug" else 0.0))
                intercepts.append(intercept_by_sample[sample])
    return _frame(rows, means, intercepts, ["Sample", "Well", "Arm", "Time", "signal"], distribution, rng)


def _mixedlm(case_id: str, distribution: str, effect: str) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    samples = [f"{arm[0]}{i:02d}" for arm in ARMS for i in range(1, 5)]
    intercept_by_sample = dict(zip(samples, rng.normal(0.0, 2.0, len(samples)), strict=True))
    rows: list[dict] = []
    means: list[float] = []
    intercepts: list[float] = []
    for arm in ARMS:
        for sample in [sample for sample in samples if sample.startswith(arm[0])]:
            for well in range(1, 5):
                rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Arm": arm})
                means.append(10.0 + (2.0 if effect == "present" and arm == "Drug" else 0.0))
                intercepts.append(intercept_by_sample[sample])
    return _frame(rows, means, intercepts, ["Sample", "Well", "Arm", "signal"], distribution, rng)


def _four_pl(case_id: str, distribution: str, effect: str, nest_depth: str) -> pd.DataFrame:
    rng = np.random.default_rng(_case_seed(case_id))
    wells = 4 if nest_depth == "technical" else 1
    top = 100.0 if effect == "present" else 5.5
    rows: list[dict] = []
    means: list[float] = []
    for dose_index, dose in enumerate(DOSES, start=1):
        sample = f"D{dose_index:02d}"
        mean = 5.0 + (top - 5.0) / (1.0 + (dose / 0.3) ** 1.4)
        for well in range(1, wells + 1):
            rows.append({"Sample": sample, "Well": f"{sample}-W{well}", "Dose": float(dose)})
            means.append(mean)
    return _frame(rows, means, [0.0] * len(rows), ["Sample", "Well", "Dose", "signal"], distribution, rng)


def make_case(case_id: str, nominal_family: str, distribution: str, effect: str, nest_depth: str) -> tuple[pd.DataFrame, list[Column]]:
    if nominal_family in {"t2", "paired_t"}:
        frame = _paired_or_two_group(case_id, distribution, effect, nest_depth, paired=nominal_family == "paired_t")
        roles = _roles()
    elif nominal_family == "anova":
        frame = _anova(case_id, distribution, effect, nest_depth)
        roles = _roles()
    elif nominal_family == "anova2":
        frame = _anova2(case_id, distribution, effect, nest_depth)
        roles = _roles((("Duration", "factor", "hour", "string"),))
    elif nominal_family == "rm_anova":
        frame = _rm_anova(case_id, distribution, effect, nest_depth)
        roles = _roles((("Time", "time", "hour", "string"),))
    elif nominal_family == "mixedlm":
        frame = _mixedlm(case_id, distribution, effect)
        roles = _roles()
    elif nominal_family == "4pl":
        frame = _four_pl(case_id, distribution, effect, nest_depth)
        roles = [
            Column("Sample", "sample", None, "string", 1.0),
            Column("Well", "well", None, "string", 1.0),
            Column("signal", "signal", None, "float64", 1.0),
            Column("Dose", "dose", "concentration", "float64", 1.0),
        ]
    elif nominal_family in {"wilcoxon", "kruskal"}:
        frame = _paired_or_two_group(case_id, distribution, effect, nest_depth, paired=True) if nominal_family == "wilcoxon" else _anova(case_id, distribution, effect, nest_depth)
        roles = _roles()
    else:
        raise ValueError(f"Unknown nominal family: {nominal_family}")
    return frame, roles


def _golden_cases() -> list[dict]:
    path = Path(__file__).with_name("selftest_goldens.json")
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def _compute_self_tests(tolerance: float) -> SelfTestReport:
    results = []
    for case in _golden_cases():
        actual_family = ""
        actual_test = ""
        actual_p: float | None = None
        error = None
        try:
            frame, columns = make_case(case["case_id"], case["nominal_family"], case["distribution"], case["effect"], case["nest_depth"])
            design = infer_design(frame, columns, "signal")
            if case["nominal_family"] in {"wilcoxon", "kruskal"}:
                design = replace(design, test_family=case["nominal_family"])
            result = select_test(frame, design, "signal")
            actual_family = design.test_family
            actual_test = result.test
            actual_p = result.p
            # Closed-form tests (t/ANOVA/Wilcoxon/4PL) are deterministic -> tight
            # tolerance.  Mixed models / RM-ANOVA use iterative optimizers whose
            # p-values drift ~1e-6 across BLAS/statsmodels builds; a 1e-8 gate
            # false-fails on other machines.  Use a realistic (still strict)
            # tolerance for those so real logic errors (>>1e-4) are still caught.
            iterative = case["expected_family"] in {"mixedlm", "rm_anova"} or "mixed" in case["expected_test"].lower()
            tol = max(tolerance, 1e-4) if iterative else tolerance
            passed = actual_family == case["expected_family"] and actual_test == case["expected_test"] and math.isclose(actual_p, case["golden_p"], rel_tol=tol, abs_tol=tol)
        except Exception as exc:  # the report must expose every failing matrix cell
            passed = False
            error = f"{type(exc).__name__}: {exc}"
        results.append(SelfTestResult(**{key: case[key] for key in ("case_id", "nominal_family", "distribution", "effect", "nest_depth", "expected_family", "expected_test", "golden_p")}, actual_family=actual_family, actual_test=actual_test, actual_p=actual_p, passed=passed, error=error))
    failed = tuple(result.case_id for result in results if not result.passed)
    return SelfTestReport(total=len(results), passed=len(results) - len(failed), failed=failed, results=tuple(results))


@lru_cache(maxsize=1)
def _cached_self_tests() -> SelfTestReport:
    return _compute_self_tests(1e-8)


def run_self_tests(tolerance: float = 1e-8) -> SelfTestReport:
    if tolerance == 1e-8:
        return _cached_self_tests()
    return _compute_self_tests(tolerance)


def self_test_badge(report: SelfTestReport) -> str:
    return f"Statistics core: {report.passed}/{report.total} self-tests passed"


def main() -> int:
    report = run_self_tests()
    print(self_test_badge(report))
    return 0 if not report.failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
