from dataclasses import replace
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from contracts import Column, Design, DosePoint, FourPL, GroupSummary, SelfTests, Stats, from_dict, to_json
from design.infer import infer_design
from ingest import ingest_file
from stats.engine import analyze_ingest
from stats.fixtures import synthetic_pseudoreplication_fixture
from stats.selector import _eta_ci, _wilcoxon_location_ci, bh_adjust, build_plate_payload, pairwise_tests, pseudoreplication_comparison, select_test
from stats.report import format_pvalue_line
from stats.selftest import main as selftest_main, run_self_tests, self_test_badge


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
    assert design.response == "signal"
    assert design.subject_col == "subject"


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

    assert design.factors["arm"] == arms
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


def test_infer_preserves_declared_factor_order() -> None:
    frame = pd.DataFrame({"arm": ["vehicle", "drug", "vehicle", "drug"], "signal": [1.0, 2.0, 3.0, 4.0]})
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    assert design.factors["arm"] == ["vehicle", "drug"]


def test_selector_chooses_ttest_when_group_assumptions_pass() -> None:
    frame = pd.DataFrame(
        {"arm": ["control"] * 5 + ["treated"] * 5, "signal": [1, 2, 3, 4, 5, 4, 5, 6, 7, 8]}
    )
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")

    assert result.test == "independent t-test"
    assert result.statistic == pytest.approx(-3.0)
    assert result.df == (8.0,)
    assert result.p == pytest.approx(0.01707168123378265)
    assert result.effect_name == "cohens_d"
    assert result.effect_size == pytest.approx(-1.8973665961010275)
    assert result.ci == pytest.approx((-5.306004135204166, -0.6939958647958342))
    assert result.assumptions["shapiro"] is True
    assert result.assumptions["levene"] is True
    assert result.n_used == 10


def test_selector_chooses_mann_whitney_for_nonnormal_groups() -> None:
    frame = pd.DataFrame(
        {
            "arm": ["control"] * 6 + ["treated"] * 6,
            "signal": [0, 0, 0, 0, 1, 10, 0, 0, 0, 1, 2, 20],
        }
    )
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")

    assert result.test == "Mann-Whitney U"
    assert result.statistic == pytest.approx(14.5)
    assert result.p == pytest.approx(0.5913701470998489)
    assert result.assumptions["shapiro"] is False
    assert result.effect_name == "cohens_d"
    assert result.ci is not None


def test_selector_chooses_paired_ttest_for_normal_differences() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M1", "M2", "M3", "M4", "M5"] * 2,
            "arm": ["control"] * 5 + ["treated"] * 5,
            "signal": [1, 2, 3, 4, 5, 2, 3.2, 3.8, 5.1, 5.9],
        }
    )
    design = design_for(frame, {"subject": "sample", "arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")

    assert result.test == "paired t-test"
    assert result.statistic == pytest.approx(14.142135623730951)
    assert result.df == (4.0,)
    assert result.p == pytest.approx(0.00014512817061319757)
    assert result.effect_name == "cohens_dz"
    assert result.effect_size == pytest.approx(6.32455532033676)
    assert result.assumptions["shapiro_differences"] is True


def test_selector_chooses_exact_wilcoxon_for_nonnormal_differences() -> None:
    frame = pd.DataFrame(
        {
            "subject": [f"M{i}" for i in range(8)] * 2,
            "arm": ["control"] * 8 + ["treated"] * 8,
            "signal": list(range(8)) + [1, 2, 3, 4, 5, 6, 7, 12],
        }
    )
    design = design_for(frame, {"subject": "sample", "arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")

    assert result.test == "Wilcoxon signed-rank"
    assert result.statistic == pytest.approx(0.0)
    assert result.p == pytest.approx(0.0078125)
    assert result.assumptions["shapiro_differences"] is False
    assert result.df == (8.0,)


def test_selector_uses_anova_and_tukey_with_bh_for_three_groups() -> None:
    frame = pd.DataFrame(
        {
            "arm": ["low"] * 5 + ["mid"] * 5 + ["high"] * 5,
            "signal": [1, 2, 3, 4, 5, 2, 3, 4, 5, 6, 4, 5, 6, 7, 8],
        }
    )
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    omnibus = select_test(frame, design, "signal")
    contrasts = pairwise_tests(frame, design, "signal")

    assert omnibus.test == "one-way ANOVA"
    assert omnibus.statistic == pytest.approx(4.666666666666664)
    assert omnibus.p == pytest.approx(0.03167635202407839)
    assert omnibus.effect_name == "eta_squared"
    assert omnibus.ci == pytest.approx((0.0, 0.6428731695458317))
    assert contrasts[0].test == "Tukey HSD"
    assert contrasts[1].statistic == pytest.approx(4.242640687119288)
    assert [item.p for item in contrasts] == pytest.approx([0.59077061, 0.02772192, 0.15457997])
    assert [item.p_adj for item in contrasts] == [item.p for item in contrasts]
    assert all(item.correction == "Tukey" for item in contrasts)
    assert len(omnibus.comparisons) == 3
    assert [item.a for item in omnibus.comparisons] == ["low", "low", "mid"]
    assert [item.b for item in omnibus.comparisons] == ["mid", "high", "high"]
    assert [item.significant for item in omnibus.comparisons] == [False, True, False]


def test_selector_uses_kruskal_and_dunn_for_nonnormal_groups() -> None:
    frame = pd.DataFrame(
        {
            "arm": ["low"] * 6 + ["mid"] * 6 + ["high"] * 6,
            "signal": [0, 0, 0, 0, 1, 10, 0, 0, 1, 2, 3, 20, 0, 1, 2, 3, 4, 30],
        }
    )
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    omnibus = select_test(frame, design, "signal")
    contrasts = pairwise_tests(frame, design, "signal")

    assert omnibus.test == "Kruskal-Wallis"
    assert omnibus.statistic == pytest.approx(2.848952590959204)
    assert omnibus.p == pytest.approx(0.2406344515651748)
    assert omnibus.assumptions["shapiro_residuals"] is False
    assert omnibus.ci is not None
    assert contrasts[0].test == "Dunn"
    assert len(contrasts) == 3
    assert len({item.p for item in contrasts}) == 3
    assert [item.statistic for item in contrasts] == pytest.approx(
        [-1.0060456720032946, -1.6767427866721576, -0.670697114668863]
    )
    assert [item.p for item in contrasts] == pytest.approx(
        [0.3143936006056893, 0.09359278992305888, 0.5024135013214976]
    )
    assert [item.p_adj for item in contrasts] == pytest.approx(
        [0.471590400908534, 0.28077836976917664, 0.5024135013214976]
    )
    assert all(item.correction == "BH" and item.p_adj >= item.p for item in contrasts)


def test_selector_two_way_interaction_matches_statsmodels() -> None:
    rows = []
    for arm, arm_value in [("low", 0), ("high", 2)]:
        for duration, duration_value in [("short", 0), ("long", 3)]:
            for index, noise in enumerate([-0.3, -0.1, 0.1, 0.3]):
                rows.append(
                    {
                        "arm": arm,
                        "duration": duration,
                        "signal": arm_value + duration_value + 2 * arm_value * duration_value + noise,
                        "sample": f"{arm}-{duration}-{index}",
                    }
                )
    frame = pd.DataFrame(rows)
    design = design_for(
        frame,
        {"arm": "factor", "duration": "factor", "signal": "signal", "sample": "sample"},
    )

    result = select_test(frame, design, "signal")

    assert result.test == "two-way ANOVA (interaction)"
    assert result.statistic == pytest.approx(2160.0)
    assert result.df == (1.0, 12.0)
    assert result.p == pytest.approx(6.430895174435174e-15)
    assert result.effect_name == "partial_eta_squared"
    assert result.effect_size == pytest.approx(144.0 / 144.8)
    assert result.ci == pytest.approx((0.9849647473905031, 0.997159708735965))


def test_bh_adjustment_matches_statsmodels() -> None:
    assert bh_adjust([0.01, 0.04, 0.2]) == pytest.approx([0.03, 0.06, 0.2])
    assert bh_adjust([]) == []
    assert bh_adjust([0.0, 1.0]) == pytest.approx([0.0, 1.0])


def test_selector_repeated_measures_matches_mixedlm() -> None:
    rows = []
    for subject_index in range(8):
        for time in range(4):
            rows.append(
                {
                    "subject": f"M{subject_index + 1}",
                    "arm": "control" if subject_index < 4 else "treated",
                    "time": time,
                    "well": f"M{subject_index + 1}-W{time + 1}",
                    "signal": np.sin(subject_index) * 2
                    + (1.5 if subject_index >= 4 else 0)
                    + time * 0.4
                    + np.cos((subject_index + 1) * (time + 2)) * 0.3,
                }
            )
    frame = pd.DataFrame(rows)
    design = design_for(
        frame,
        {"subject": "sample", "arm": "factor", "time": "time", "well": "well", "signal": "signal"},
    )

    result = select_test(frame, design, "signal")

    assert design.test_family == "rm_anova"
    assert result.test == "mixed linear model"
    assert result.statistic == pytest.approx(-0.18260810276442804)
    assert result.p == pytest.approx(0.8551055261649344, abs=1e-8)
    assert result.effect_name == "cohens_d_total"
    assert result.effect_size == pytest.approx(-0.12912342776433666)
    assert result.ci == pytest.approx((-1.5150272521140107, 1.2567803965853372), abs=1e-7)
    assert result.notes["standardization"] == "total_sd"
    assert result.assumptions["shapiro_residuals"] is False
    assert result.assumptions["shapiro_p"] == pytest.approx(0.03569869365697384)
    assert result.assumptions["icc"] == pytest.approx(0.9564643140941892, abs=1e-7)
    assert result.n_used == 32


def test_explicit_wilcoxon_family_uses_signed_rank_not_independent_groups() -> None:
    frame = pd.DataFrame(
        {
            "subject": ["M1", "M2", "M3", "M4", "M1", "M2", "M3", "M4"],
            "arm": ["control"] * 4 + ["treated"] * 4,
            "signal": [1, 2, 3, 4, 2, 3, 4, 10],
        }
    )
    design = replace(
        design_for(frame, {"subject": "sample", "arm": "factor", "signal": "signal"}),
        test_family="wilcoxon",
    )

    result = select_test(frame, design, "signal")

    assert result.test == "Wilcoxon signed-rank"
    assert result.df == (4.0,)


def test_selector_four_parameter_logistic_dose_response() -> None:
    frame = pd.DataFrame(
        {
            "dose": [0.01, 0.1, 1, 10, 100, 1000],
            "signal": [100.3799099549391, 99.48277715046781, 95.35192455177858, 59.7, 24.948075448221406, 20.217222849532174],
        }
    )
    design = design_for(frame, {"dose": "dose", "signal": "signal"})

    result = select_test(frame, design, "signal")

    assert result.test == "four-parameter logistic regression"
    assert result.df == (3.0, 2.0)
    assert result.p == pytest.approx(4.898566224071217e-05)
    assert result.effect_name == "ec50"
    assert result.effect_size == pytest.approx(9.86530223)
    assert result.ci == pytest.approx((9.17515821, 10.60735802))
    assert result.assumptions["shapiro_residuals"] is True
    assert isinstance(result.dose_fit, FourPL)
    assert result.dose_fit.ec50 == pytest.approx(result.effect_size)
    assert len(result.dose_fit.cov) == 4
    assert len(result.dose_points) == 6
    assert all(isinstance(point, DosePoint) for point in result.dose_points)


def test_pseudoreplication_fixture_is_frozen_and_comparison_reverses_inference() -> None:
    frame = synthetic_pseudoreplication_fixture()
    repeated = synthetic_pseudoreplication_fixture()
    design = design_for(
        frame,
        {"Sample": "sample", "Well": "well", "Arm": "factor", "Abs 450": "signal"},
        signal="Abs 450",
    )

    result = pseudoreplication_comparison(frame, design, "Abs 450")

    pd.testing.assert_frame_equal(frame, repeated)
    assert len(frame) == 24
    assert frame["Sample"].nunique() == 6
    assert frame.groupby("Arm")["Sample"].nunique().to_dict() == {"Vehicle": 3, "Drug": 3}
    assert design.test_family == "mixedlm"
    assert result.test == "mixed linear model"
    assert result.alt is not None
    assert result.alt.test == "naive well-level Welch t-test"
    assert result.alt.p < 0.005
    assert result.p > 0.05
    assert result.assumptions["icc"] > 0.8
    assert result.n_used == result.alt.n_used == 24
    assert result.notes["n_bio"] == "6"
    assert result.notes["n_tech"] == "4"
    assert result.notes["unit"] == "subject"
    assert result.notes["subjects_per_arm"] == "Vehicle:3;Drug:3"
    assert result.alt.notes["unit"] == "well"


def test_pseudoreplication_comparison_is_deterministic() -> None:
    frame = synthetic_pseudoreplication_fixture()
    design = design_for(
        frame,
        {"Sample": "sample", "Well": "well", "Arm": "factor", "Abs 450": "signal"},
        signal="Abs 450",
    )

    first = pseudoreplication_comparison(frame, design, "Abs 450")
    second = pseudoreplication_comparison(frame, design, "Abs 450")

    assert first.p == second.p
    assert first.alt is not None and second.alt is not None
    assert first.alt.p == second.alt.p


def test_pvalue_line_prints_computed_naive_and_honest_values_side_by_side() -> None:
    frame = synthetic_pseudoreplication_fixture()
    design = design_for(
        frame,
        {"Sample": "sample", "Well": "well", "Arm": "factor", "Abs 450": "signal"},
        signal="Abs 450",
    )
    result = pseudoreplication_comparison(frame, design, "Abs 450")
    assert result.alt is not None

    line = format_pvalue_line(result)

    assert line == f"naive p={result.alt.p:.6g} | honest p={result.p:.6g}"


def test_stats_are_canonical_json_serializable_with_factual_notes() -> None:
    frame = pd.DataFrame({"arm": ["control"] * 5 + ["treated"] * 5, "signal": [1, 2, 3, 4, 5, 4, 5, 6, 7, 8]})
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")
    payload = json.loads(to_json(result))

    assert isinstance(result.df, tuple)
    assert isinstance(result.notes, dict)
    assert payload["effect_name"] == "cohens_d"
    assert payload["notes"]["n"] == "10"
    assert payload["notes"]["shapiro"] == "pass"
    assert payload["groups"][0]["n"] == 5


def test_technical_groups_are_summarized_at_subject_level() -> None:
    frame = synthetic_pseudoreplication_fixture()
    design = design_for(
        frame,
        {"Sample": "sample", "Well": "well", "Arm": "factor", "Abs 450": "signal"},
        signal="Abs 450",
    )

    result = pseudoreplication_comparison(frame, design, "Abs 450")

    assert [group.n for group in result.groups] == [3, 3]
    assert all(len(group.values) == 3 for group in result.groups)
    assert all(group.sem == pytest.approx(group.sd / 3**0.5) for group in result.groups)


def test_canonical_plate_pseudoreplication_flip_and_contract_roundtrip() -> None:
    path = Path(__file__).resolve().parents[1] / "data" / "plate_run_07.xlsx"
    ingest = ingest_file(path)
    original_records = json.loads(json.dumps(ingest.records))

    design, result = analyze_ingest(ingest, endpoint=24)

    assert ingest.records == original_records
    assert design.response == "Abs 450"
    assert design.response_unit is not None
    assert design.subject_col == "Sample"
    assert design.replication.level == "technical"
    assert design.replication.n_bio == 6
    assert design.replication.n_tech == 4
    assert design.test_family == "mixedlm"
    assert result.test == "mixed linear model"
    assert result.self_tests == SelfTests(passed=60, total=60)
    assert result.alt is not None
    assert result.alt.p < 0.01
    assert result.p > 0.05
    assert result.n_used == 24
    assert result.notes["unit"] == "subject"
    assert result.alt.notes["unit"] == "well"
    assert "6 subject clusters" in result.notes["df"]
    assert len(result.plate) == 34
    assert sum(well.role == "sample" for well in result.plate) == 24
    assert sum(well.role == "standard" for well in result.plate) == 8
    assert sum(well.role == "blank" for well in result.plate) == 2
    serialized_design = to_json(design)
    serialized_stats = to_json(result)
    assert to_json(from_dict(Design, json.loads(serialized_design))) == serialized_design
    assert to_json(from_dict(Stats, json.loads(serialized_stats))) == serialized_stats
    _, repeated = analyze_ingest(ingest, endpoint=24)
    assert to_json(repeated) == serialized_stats


def test_runtime_self_test_matrix_matches_all_independent_goldens() -> None:
    report = run_self_tests()

    assert report.total == 60
    assert report.passed == 60
    assert report.failed == ()
    assert self_test_badge(report) == "Statistics core: 60/60 self-tests passed"
    assert {item.nominal_family for item in report.results} == {
        "t2", "paired_t", "anova", "anova2", "rm_anova", "mixedlm", "4pl", "wilcoxon", "kruskal"
    }
    assert {item.distribution for item in report.results} == {"normal", "skew"}
    assert {item.effect for item in report.results} == {"absent", "present"}
    assert {item.nest_depth for item in report.results} == {"biological", "technical"}


def test_runtime_self_test_matrix_is_deterministic() -> None:
    first = run_self_tests()
    second = run_self_tests()

    assert first == second
    assert self_test_badge(first) == f"Statistics core: {first.passed}/{first.total} self-tests passed"


def test_self_test_cli_prints_computed_count(capsys: pytest.CaptureFixture[str]) -> None:
    assert selftest_main() == 0
    assert capsys.readouterr().out.strip() == self_test_badge(run_self_tests())


@pytest.mark.parametrize(
    ("differences", "expected_hl", "expected_ci"),
    [
        ([1, 1, 1, 1, 1, 1, 1, 5], 1.0, (1.0, 5.0)),
        ([2, 2, 2], 2.0, (2.0, 2.0)),
        ([-1, 0, 0, 0, 0, 0, 0, 9], 0.0, (-1.0, 9.0)),
    ],
)
def test_wilcoxon_hl_interval_is_ordered_for_ties_and_outliers(
    differences: list[float], expected_hl: float, expected_ci: tuple[float, float]
) -> None:
    values = np.asarray(differences, dtype=float)
    walsh = np.add.outer(values, values)[np.triu_indices(len(values))] / 2

    lower, upper = _wilcoxon_location_ci(values)

    assert float(np.median(walsh)) == pytest.approx(expected_hl)
    assert (lower, upper) == pytest.approx(expected_ci)
    assert lower <= expected_hl <= upper


def test_noncentral_f_effect_intervals_use_estimand_specific_scales() -> None:
    ordinary = _eta_ci(4.666666666666664, 2, 12, 15)
    partial = _eta_ci(2160.0, 1, 12, 12)

    assert ordinary == pytest.approx((0.0, 0.6428731695458317))
    assert partial == pytest.approx((0.9849647473905031, 0.997159708735965))


def test_zero_factor_scope_trace_returns_targeted_unsupported_design_error() -> None:
    path = Path(__file__).resolve().parents[1] / "data" / "scope_trace.csv"
    ingest = ingest_file(path)

    with pytest.raises(ValueError, match="zero-factor time-series trace"):
        analyze_ingest(ingest, signal="Vm [mV]")


def test_wilcoxon_reports_rank_sum_and_hodges_lehmann_ci() -> None:
    differences = np.array([1, 2, 3, 4, 5, 6, 7, -2], dtype=float)
    count = len(differences)
    frame = pd.DataFrame(
        {
            "subject": [f"M{index}" for index in range(count)] * 2,
            "arm": ["control"] * count + ["treated"] * count,
            "signal": np.concatenate([np.zeros(count), differences]),
        }
    )
    design = replace(
        design_for(frame, {"subject": "sample", "arm": "factor", "signal": "signal"}),
        test_family="wilcoxon",
    )

    result = select_test(frame, design, "signal")
    walsh = np.add.outer(differences, differences)[np.triu_indices(count)] / 2
    location = float(np.median(walsh))

    assert result.statistic == pytest.approx(2.5)
    assert result.p == pytest.approx(0.03125)
    assert location == pytest.approx(3.5)
    assert result.ci == pytest.approx((0.5, 6.0))


def test_welch_cohens_d_uses_average_variance_not_standard_error() -> None:
    left = np.array([-2, -1, -0.5, 0, 0.5, 1, 2], dtype=float)
    right = np.array([-3, -1, 1, 3, 5, 7, 9], dtype=float)
    frame = pd.DataFrame({"arm": ["left"] * len(left) + ["right"] * len(right), "signal": np.concatenate([left, right])})
    design = design_for(frame, {"arm": "factor", "signal": "signal"})

    result = select_test(frame, design, "signal")
    average_sd = np.sqrt((left.var(ddof=1) + right.var(ddof=1)) / 2)

    assert result.test == "Welch t-test"
    assert result.effect_size == pytest.approx((left.mean() - right.mean()) / average_sd)


def test_qpcr_condition_is_paired_and_subject_clustered() -> None:
    ingest = ingest_file(Path(__file__).resolve().parents[1] / "data" / "qpcr_ct.csv")
    frame = pd.DataFrame.from_records(ingest.records)

    design = infer_design(frame, ingest.columns, "Ct")
    result = select_test(frame, design, "Ct")

    assert design.pairing is True
    assert design.subject_col == "Sample"
    assert design.replication.n_bio == 8
    assert design.test_family == "mixedlm"
    assert list(design.factors)[0] == "Condition"
    assert result.test == "mixed linear model"
    assert result.p == pytest.approx(0.000576247697179945, rel=1e-5)
    assert "8 subject clusters" in result.notes["df"]
    assert result.notes["unit"] == "subject"


def test_analyze_ingest_accepts_explicit_signal_for_multi_signal_files() -> None:
    ingest = ingest_file(Path(__file__).resolve().parents[1] / "data" / "qpcr_ct.csv")
    records = [{**row, "Ct2": row["Ct"]} for row in ingest.records]
    columns = [*ingest.columns, Column("Ct2", "signal", None, "numeric", 0.97)]
    multi = replace(ingest, records=records, columns=columns)

    with pytest.raises(ValueError, match="choose a signal"):
        analyze_ingest(multi)
    design, result = analyze_ingest(multi, signal="Ct2")

    assert design.response == "Ct2"
    assert result.test == "mixed linear model"


def test_canonical_mixed_effect_is_standardized_by_total_sd() -> None:
    ingest = ingest_file(Path(__file__).resolve().parents[1] / "data" / "plate_run_07.xlsx")

    _, result = analyze_ingest(ingest, endpoint=24)

    assert result.effect_name == "cohens_d_total"
    assert result.effect_size == pytest.approx(1.036125364057328)
    assert result.notes["standardization"] == "total_sd"


def test_analyze_ingest_populates_qc_from_canonical_controls() -> None:
    ingest = ingest_file(Path(__file__).resolve().parents[1] / "data" / "plate_run_07.xlsx")

    _, result = analyze_ingest(
        ingest,
        endpoint=24,
        qc_options={"saturation_threshold": 1.0, "expected_wells": 34},
    )

    assert set(result.qc) == {
        "z_prime", "saturation_pct", "baseline_drift_slope", "snr",
        "missing_well_count", "hampel_outlier_count",
    }
    assert result.qc["missing_well_count"] == 0.0
    assert all(value is not None and np.isfinite(value) for value in result.qc.values())


def test_plate_control_roles_use_exact_labels_not_substrings() -> None:
    frame = pd.DataFrame(
        {
            "Well": ["A1", "A2", "A3"],
            "Arm": ["Nonstandard", "Blankish", "Vehicle"],
            "signal": [1.0, 2.0, 3.0],
        }
    )
    design = design_for(frame, {"Well": "well", "Arm": "factor", "signal": "signal"})

    wells = build_plate_payload(frame, design, "signal")

    assert [well.role for well in wells] == ["sample", "sample", "sample"]
