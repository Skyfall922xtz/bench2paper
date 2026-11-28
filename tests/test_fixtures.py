"""Fixtures: computed numbers, frozen seed, pseudo-replication, JSON round-trip."""

import json

from contracts import Design, Stats, from_dict, to_dict
from tests.fixtures import stats_fixture as F


def test_frozen_seed_satisfies_pseudoreplication():
    seed, p_honest, p_naive = F._find_seed()
    assert seed == F.FROZEN_SEED  # cached constant is the first valid seed
    assert p_naive < 0.005
    assert p_honest > 0.05


def test_plate_numbers_are_computed():
    d, s = F.build_plate()
    assert s.test == "two-way ANOVA"
    assert s.df == (1.0, 20.0)  # 3 mice/arm -> error df = 2*5*(3-1) = 20
    assert s.statistic > 0
    assert len(s.groups) == 2 and all(g.n == 3 for g in s.groups)
    assert len(s.timecourse) == 5
    assert len(s.plate) == 96
    # honest endpoint ns, naive significant
    assert s.comparisons[0].p_adj > 0.05
    assert s.alt is not None and s.alt.p < 0.005


def test_plate_build_is_byte_stable():
    a = to_dict(F.build_plate()[1])
    b = to_dict(F.build_plate()[1])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_dose_fit_recovers_truth():
    d, s = F.build_dose()
    fit = s.dose_fit
    assert fit.r2 > 0.99
    assert 2.0 < fit.ec50 < 4.0  # truth 3.0
    assert 1.0 < fit.hill < 1.7  # truth 1.3
    lo, hi = fit.ec50_ci
    assert lo < fit.ec50 < hi
    assert len(fit.cov) == 4 and len(fit.cov[0]) == 4
    assert len(s.dose_points) == 12


def test_json_round_trip():
    d, s = F.build_plate()
    d2 = from_dict(Design, to_dict(d))
    s2 = from_dict(Stats, to_dict(s))
    assert d2.replication.n_biological == 3
    assert s2.df == s.df
    assert s2.alt is not None and abs(s2.alt.p - s.alt.p) < 1e-12
    assert len(s2.timecourse) == 5
    assert s2.timecourse[0].groups[0].label == s.timecourse[0].groups[0].label
    assert len(s2.comparisons) == 1


def test_dose_json_round_trip():
    d, s = F.build_dose()
    s2 = from_dict(Stats, to_dict(s))
    assert s2.dose_fit is not None
    assert abs(s2.dose_fit.ec50 - s.dose_fit.ec50) < 1e-9
    assert len(s2.dose_points) == 12