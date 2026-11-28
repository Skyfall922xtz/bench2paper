from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from qc.metrics import qc_metrics


QC_KEYS = {
    "z_prime",
    "saturation_pct",
    "baseline_drift_slope",
    "snr",
    "missing_well_count",
    "hampel_outlier_count",
}


def control_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Well": ["P1", "N1", "V1", "P2", "N2", "V2"],
            "group": ["positive", "negative", "vehicle", "positive", "negative", "vehicle"],
            "signal": [1.0, 9.0, 4.0, 3.0, 7.0, 6.0],
        }
    )


def metrics(frame: pd.DataFrame, **overrides: object) -> dict[str, float]:
    arguments: dict[str, object] = {
        "signal": "signal",
        "positive_label": "positive",
        "negative_label": "negative",
        "vehicle_label": "vehicle",
        "group_col": "group",
        "saturation_threshold": 7.0,
        "expected_wells": 7,
        "well_col": "Well",
    }
    arguments.update(overrides)
    return qc_metrics(frame, **arguments)  # type: ignore[arg-type]


def test_qc_metrics_match_hand_computed_values_and_exact_keys() -> None:
    result = metrics(control_frame())

    assert set(result) == QC_KEYS
    assert all(type(value) is float for value in result.values())
    assert result == pytest.approx(
        {
            "z_prime": -0.4142135623730951,
            "saturation_pct": 33.333333333333336,
            "baseline_drift_slope": 2.0,
            "snr": -3.0,
            "missing_well_count": 1.0,
            "hampel_outlier_count": 0.0,
        }
    )


def test_baseline_drift_uses_supplied_time_column_instead_of_row_order() -> None:
    frame = control_frame()
    frame["elapsed"] = [0.0, 0.0, 10.0, 0.0, 0.0, 0.0]

    result = metrics(frame, time_col="elapsed")

    assert result["baseline_drift_slope"] == pytest.approx(-0.2)


def test_saturation_includes_signals_equal_to_threshold() -> None:
    result = metrics(control_frame(), saturation_threshold=9.0)

    assert result["saturation_pct"] == pytest.approx(16.666666666666664)


@pytest.mark.parametrize(
    ("expected_wells", "expected_missing"),
    [
        (8, 2.0),
        (["P1", "N1", "V1", "P2", "N2", "V2", "V3", "V4"], 2.0),
        (4, 0.0),
    ],
)
def test_missing_well_count_uses_expected_total_and_zero_floor(
    expected_wells: int | list[str], expected_missing: float
) -> None:
    result = metrics(control_frame(), expected_wells=expected_wells)

    assert result["missing_well_count"] == expected_missing


def test_missing_well_count_matches_expected_ids_not_only_totals() -> None:
    frame = control_frame()

    result = metrics(frame, expected_wells=["P1", "N1", "MISSING", "V2"])

    assert result["missing_well_count"] == 1.0


def test_nonfinite_signals_are_excluded_from_qc_statistics() -> None:
    frame = pd.concat(
        [
            control_frame(),
            pd.DataFrame({"Well": ["P3", "V3"], "group": ["positive", "vehicle"], "signal": [np.inf, 5.0]}),
        ],
        ignore_index=True,
    )

    result = metrics(frame, saturation_threshold=7.0, expected_wells=8)

    assert result["saturation_pct"] == pytest.approx(2 / 7 * 100)
    assert result["z_prime"] == pytest.approx(-0.4142135623730951)
    assert result["hampel_outlier_count"] == 0.0


def test_missing_well_count_ignores_duplicate_and_missing_well_ids() -> None:
    frame = control_frame()
    frame.loc[3, "Well"] = "P1"
    frame.loc[4, "Well"] = None

    result = metrics(frame, expected_wells=6)

    assert result["missing_well_count"] == 2.0


def test_missing_well_count_handles_no_observed_well_ids() -> None:
    frame = control_frame()
    frame["Well"] = None

    result = metrics(frame, expected_wells=3)

    assert result["missing_well_count"] == 3.0


def test_hampel_uses_std_fallback_when_global_mad_is_zero() -> None:
    frame = pd.DataFrame(
        {
            "Well": [f"W{index}" for index in range(1, 15)],
            "group": ["positive"] * 2
            + ["negative"] * 2
            + ["vehicle"] * 10,
            "signal": [9.0, 11.0, 10.1, 10.9] + [10.0] * 9 + [100.0],
        }
    )

    result = metrics(frame, expected_wells=14)

    assert result["hampel_outlier_count"] == 1.0


def test_identical_control_means_raise_value_error() -> None:
    frame = control_frame()
    frame.loc[frame["group"] == "negative", "signal"] = [1.0, 3.0]

    with pytest.raises(ValueError, match="means must differ"):
        metrics(frame)


def test_constant_controls_raise_value_error_for_undefined_snr() -> None:
    frame = control_frame()
    frame.loc[frame["group"].isin(["positive", "negative"]), "signal"] = 5.0

    with pytest.raises(ValueError, match="means must differ"):
        metrics(frame)


def test_zero_variance_controls_with_different_means_raise_value_error() -> None:
    frame = control_frame()
    frame.loc[frame["group"] == "positive", "signal"] = 1.0
    frame.loc[frame["group"] == "negative", "signal"] = 3.0

    with pytest.raises(ValueError, match="nonzero combined variance"):
        metrics(frame)


@pytest.mark.parametrize("column", ["signal", "group", "Well"])
def test_missing_required_column_raises_clear_value_error(column: str) -> None:
    frame = control_frame().drop(columns=column)

    with pytest.raises(ValueError, match=f"missing required column.*{column}"):
        metrics(frame)


def test_missing_time_column_raises_clear_value_error() -> None:
    with pytest.raises(ValueError, match="missing required column.*elapsed"):
        metrics(control_frame(), time_col="elapsed")


@pytest.mark.parametrize("label", ["positive", "negative", "vehicle"])
def test_missing_required_label_raises_clear_value_error(label: str) -> None:
    frame = control_frame()
    frame = frame.loc[frame["group"] != label]

    with pytest.raises(ValueError, match=label):
        metrics(frame)


@pytest.mark.parametrize("label", ["positive", "negative"])
def test_fewer_than_two_controls_raises_clear_value_error(label: str) -> None:
    frame = control_frame()
    first_index = frame.index[frame["group"] == label][0]
    frame = frame.loc[~((frame["group"] == label) & (frame.index == first_index))]

    with pytest.raises(ValueError, match=f"fewer than 2 {label} control"):
        metrics(frame)


@pytest.mark.parametrize("threshold", [math.nan, math.inf, -math.inf])
def test_nonfinite_saturation_threshold_raises_value_error(threshold: float) -> None:
    with pytest.raises(ValueError, match="saturation_threshold must be finite"):
        metrics(control_frame(), saturation_threshold=threshold)


def test_no_vehicle_rows_raises_clear_value_error() -> None:
    frame = control_frame()
    frame["group"] = frame["group"].replace({"vehicle": "positive"})

    with pytest.raises(ValueError, match="no vehicle data"):
        metrics(frame)


@pytest.mark.parametrize(
    "expected_wells",
    [0, -1, 1.5, True, [], [""], ["W1", "W1"], [1], ["W1", None]],
)
def test_invalid_expected_wells_raise_clear_value_error(expected_wells: object) -> None:
    with pytest.raises(ValueError, match="expected_wells"):
        metrics(control_frame(), expected_wells=expected_wells)
