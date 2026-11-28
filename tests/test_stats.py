from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from contracts import Column, Design
from design.infer import infer_design


def column(name: str, role: str) -> Column:
    return Column(name=name, role=role, unit=None, dtype="float64", confidence=1.0)


def design_for(
    frame: pd.DataFrame,
    roles: dict[str, str],
    signal: str = "signal",
) -> Design:
    return infer_design(frame, [column(name, role) for name, role in roles.items()], signal)


def test_infer_factors_levels_time_and_blocking() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M3", "M3", "M4", "M4"],
            "well": ["M3-W1", "M3-W2", "M4-W1", "M4-W2"],
            "arm": ["control", "treated", "control", "treated"],
            "day": [1, 2, 1, 2],
            "plate": ["P1", "P2", "P1", "P2"],
            "signal": [10.0, 11.0, 12.0, 13.0],
        }
    )
    design = design_for(
        frame,
        {
            "subject": "sample",
            "well": "well",
            "arm": "factor",
            "day": "time",
            "plate": "block",
            "signal": "signal",
        },
    )

    assert design.factors == {"arm": ["control", "treated"]}
    assert design.time_col == "day"
    assert design.dose_col is None
    assert design.blocking == "plate"
    assert design.pairing is True
    assert design.test_family == "rm_anova"


def test_infer_m3_w2_ids_as_nested_technical_replicates() -> None:
    frame = pd.DataFrame(
        {
            "well": ["M3-W1", "M3-W2", "M3-W3", "M3-W4"],
            "arm": ["treated"] * 4,
            "signal": [11.0, 12.0, 10.0, 13.0],
        }
    )
    design = design_for(frame, {"well": "well", "arm": "factor", "signal": "signal"})

    assert design.replication.level == "technical"
    assert design.replication.subject_col == "well"
    assert design.replication.technical_col == "well"
    assert design.replication.n_bio == 1
    assert design.replication.n_tech == 4
    assert design.test_family == "mixedlm"
    assert any(decision.what == "replication" for decision in design.decisions)


def test_pairing_requires_exact_subject_ids_across_time() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M1", "M2", "M3", "M4"],
            "day": [1, 1, 2, 2],
            "arm": ["control", "treated", "control", "treated"],
            "signal": [10.0, 12.0, 11.0, 13.0],
        }
    )
    design = design_for(
        frame,
        {"subject": "sample", "day": "time", "arm": "factor", "signal": "signal"},
    )

    assert design.pairing is False
    assert design.test_family == "anova2"
    assert design.replication.level == "biological"


@pytest.mark.parametrize(
    ("arms", "extra_factor", "expected"),
    [
        (["control", "treated"], False, "t2"),
        (["low", "mid", "high"], False, "anova"),
        (["control", "treated"], True, "anova2"),
    ],
)
def test_infer_independent_group_family(
    arms: list[str], extra_factor: bool, expected: str
) -> None:
    frame = pd.DataFrame({"arm": arms, "signal": np.arange(len(arms), dtype=float)})
    roles = {"arm": "factor", "signal": "signal"}
    if extra_factor:
        frame["cell"] = ["A", "B"]
        roles["cell"] = "factor"

    design = design_for(frame, roles)

    assert design.factors["arm"] == sorted(arms)
    assert design.pairing is False
    assert design.test_family == expected
    assert design.replication.n_tech == 1


def test_infer_paired_two_group_family() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M1", "M2", "M3", "M4", "M1", "M2", "M3", "M4"],
            "arm": ["control"] * 4 + ["treated"] * 4,
            "signal": [10.0, 11.0, 12.0, 13.0, 10.5, 11.5, 12.5, 13.5],
        }
    )
    design = design_for(frame, {"subject": "sample", "arm": "factor", "signal": "signal"})

    assert design.pairing is True
    assert design.test_family == "paired_t"
    assert design.replication.level == "biological"


def test_infer_dose_as_4pl_not_categorical_factor() -> None:
    frame = pd.DataFrame({"dose": [0.0, 1.0, 10.0, 100.0], "signal": [0.0, 20.0, 80.0, 95.0]})
    design = design_for(frame, {"dose": "dose", "signal": "signal"})

    assert design.dose_col == "dose"
    assert design.factors == {}
    assert design.test_family == "4pl"


def test_infer_decision_log_records_each_factual_choice() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M1", "M1", "M2", "M2"],
            "arm": ["control", "treated", "control", "treated"],
            "batch": ["B1", "B1", "B2", "B2"],
            "signal": [10.0, 12.0, 11.0, 13.0],
        }
    )
    design = design_for(
        frame,
        {"subject": "sample", "arm": "factor", "batch": "block", "signal": "signal"},
    )

    assert {decision.what for decision in design.decisions} >= {
        "factors",
        "endpoint",
        "pairing",
        "blocking",
        "replication",
        "test_family",
    }
    assert all(0.0 <= decision.confidence <= 1.0 for decision in design.decisions)
