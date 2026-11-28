"""Quality-control summaries for a tidy assay frame."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _expected_well_count(expected_wells: int | list[str]) -> int:
    if isinstance(expected_wells, bool):
        raise ValueError("expected_wells must be a positive int or a nonempty list of well IDs")
    if isinstance(expected_wells, int):
        if expected_wells <= 0:
            raise ValueError("expected_wells must be positive")
        return expected_wells
    if not isinstance(expected_wells, list) or not expected_wells:
        raise ValueError("expected_wells must be a positive int or a nonempty list of well IDs")
    if any(not isinstance(well, str) or not well.strip() for well in expected_wells):
        raise ValueError("expected_wells must contain nonempty string well IDs")
    if len(set(expected_wells)) != len(expected_wells):
        raise ValueError("expected_wells must not contain duplicate well IDs")
    return len(expected_wells)


def _vehicle_drift(
    vehicle: pd.DataFrame,
    signal: str,
    time_col: str | None,
) -> float:
    y = pd.to_numeric(vehicle[signal], errors="raise")
    y = y[np.isfinite(y)]
    if len(y) < 2:
        raise ValueError("at least two vehicle rows with nonmissing signals are required")

    if time_col is None:
        x = np.arange(len(y), dtype=float)
    else:
        times = pd.to_numeric(vehicle.loc[y.index, time_col], errors="raise")
        valid = times.notna() & np.isfinite(times)
        y = y.loc[valid]
        x = times.loc[valid].to_numpy(dtype=float)
        if len(y) < 2:
            raise ValueError("at least two vehicle rows with finite times are required")

    y_values = y.to_numpy(dtype=float)
    x_centered = x - x.mean()
    denominator = float(np.dot(x_centered, x_centered))
    if denominator == 0.0:
        raise ValueError("vehicle times must contain at least two distinct values")
    return float(np.dot(x_centered, y_values - y_values.mean()) / denominator)


def _hampel_outlier_count(signals: pd.Series) -> int:
    if len(signals) < 2:
        return 0
    median = float(signals.median())
    mad = float((signals - median).abs().median())
    scale = 1.4826 * mad if mad > 0.0 else float(signals.std(ddof=1))
    if not math.isfinite(scale):
        return 0
    return int(((signals - median).abs() > 3.0 * scale).sum())


def qc_metrics(
    frame: pd.DataFrame,
    signal: str,
    *,
    positive_label: str,
    negative_label: str,
    vehicle_label: str,
    group_col: str,
    time_col: str | None = None,
    saturation_threshold: float,
    expected_wells: int | list[str],
    well_col: str = "Well",
) -> dict[str, float]:
    """Compute assay QC metrics, raising ValueError for undefined inputs."""
    required_columns = [signal, group_col, well_col]
    if time_col is not None:
        required_columns.append(time_col)
    missing_columns = list(dict.fromkeys(col for col in required_columns if col not in frame.columns))
    if missing_columns:
        raise ValueError(f"missing required column(s): {', '.join(missing_columns)}")

    try:
        threshold = float(saturation_threshold)
    except (TypeError, ValueError) as exc:
        raise ValueError("saturation_threshold must be finite") from exc
    if not math.isfinite(threshold):
        raise ValueError("saturation_threshold must be finite")
    expected_count = _expected_well_count(expected_wells)

    try:
        numeric_signals = pd.to_numeric(frame[signal], errors="raise")
    except (TypeError, ValueError) as exc:
        raise ValueError(f"signal column {signal!r} must be numeric") from exc
    numeric_signals = numeric_signals.where(np.isfinite(numeric_signals))

    for label in (positive_label, negative_label):
        if not frame[group_col].eq(label).any():
            raise ValueError(f"missing required label {label!r} in {group_col!r}")

    positive = numeric_signals.loc[frame[group_col].eq(positive_label)].dropna()
    negative = numeric_signals.loc[frame[group_col].eq(negative_label)].dropna()
    if len(positive) < 2:
        raise ValueError(f"fewer than 2 {positive_label} control observations")
    if len(negative) < 2:
        raise ValueError(f"fewer than 2 {negative_label} control observations")

    if not frame[group_col].eq(vehicle_label).any():
        raise ValueError(f"no vehicle data for label {vehicle_label!r}")
    vehicle = frame.loc[frame[group_col].eq(vehicle_label)]
    drift = _vehicle_drift(vehicle, signal, time_col)

    positive_mean = float(positive.mean())
    negative_mean = float(negative.mean())
    mean_difference = abs(positive_mean - negative_mean)
    if mean_difference == 0.0:
        raise ValueError("positive and negative control means must differ")
    z_prime = 1.0 - 3.0 * (
        float(positive.std(ddof=1)) + float(negative.std(ddof=1))
    ) / mean_difference

    variance_sum = float(positive.var(ddof=1) + negative.var(ddof=1))
    if variance_sum <= 0.0:
        raise ValueError("positive and negative controls must have nonzero combined variance")
    snr = (positive_mean - negative_mean) / math.sqrt(variance_sum)

    observed_signals = numeric_signals.dropna()
    if observed_signals.empty:
        raise ValueError("at least one finite signal is required")
    saturation_pct = 100.0 * float((observed_signals >= threshold).sum()) / len(observed_signals)
    observed_wells = set(frame[well_col].dropna().astype(str))
    if isinstance(expected_wells, list):
        missing_well_count = len(set(expected_wells) - observed_wells)
    else:
        missing_well_count = max(0, expected_count - len(observed_wells))

    return {
        "z_prime": float(z_prime),
        "saturation_pct": float(saturation_pct),
        "baseline_drift_slope": float(drift),
        "snr": float(snr),
        "missing_well_count": float(missing_well_count),
        "hampel_outlier_count": float(_hampel_outlier_count(observed_signals)),
    }
