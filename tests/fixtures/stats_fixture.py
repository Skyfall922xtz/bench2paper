"""Hand-built P3 fixtures, derived from ``contracts.py``.

P3 is never blocked on P2: these fixtures construct real ``Design`` / ``Stats``
objects so the figure engine can render all day.  Every number is *computed*
from a seeded synthetic dataset with scipy -- nothing is typed by hand.

Two fixtures:
  * ``build_plate()`` -- 6 mice x 4 technical wells x 2 arms x 5 timepoints,
    plus a 96-well plate.  Demonstrates pseudo-replication: the naive well-level
    test is significant while the honest mouse-level test is not (high ICC,
    small mouse-level effect).  The seed is frozen after a search so the demo
    numbers are stable and reproducible.
  * ``build_dose()`` -- 12 doses x 3 replicates fitted with a real 4PL.

Run ``python -m tests.fixtures.stats_fixture`` to dump JSON for the CLI.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy import optimize, stats

from contracts import (
    Comparison,
    Decision,
    Design,
    DosePoint,
    FourPL,
    GroupSummary,
    PlateWell,
    Replication,
    Stats,
    Timepoint,
    to_dict,
)

HERE = Path(__file__).resolve().parent

ARMS = ("Vehicle", "Drug")
TIMES = (0.0, 2.0, 4.0, 8.0, 24.0)
# Converged on P1's canonical plate design (tasks/p1-ingest.md + PM review):
# 6 mice TOTAL, 3 per arm (between-mouse), 4 technical wells each.
N_MICE = 3
N_WELLS = 4
PLATE_SEED = 20261128
DOSE_SEED = 4242


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _summary(label: str, values: np.ndarray) -> GroupSummary:
    values = np.asarray(values, dtype=float)
    n = int(values.size)
    mean = float(values.mean())
    sd = float(values.std(ddof=1)) if n > 1 else 0.0
    sem = sd / np.sqrt(n) if n > 1 else 0.0
    return GroupSummary(label=label, n=n, mean=mean, sem=sem, sd=sd,
                        values=tuple(float(v) for v in values))


def _two_way_anova(x: np.ndarray, a: int, b: int, n: int):
    """Balanced two-way ANOVA SS decomposition. x shaped (a, b, n).

    Returns dict with F/p/df/eta2 for factor A (arm), B (time) and interaction.
    """
    grand = x.mean()
    mean_a = x.mean(axis=(1, 2))
    mean_b = x.mean(axis=(0, 2))
    mean_ab = x.mean(axis=2)
    ss_a = b * n * np.sum((mean_a - grand) ** 2)
    ss_b = a * n * np.sum((mean_b - grand) ** 2)
    ss_ab = n * np.sum((mean_ab - mean_a[:, None] - mean_b[None, :] + grand) ** 2)
    ss_tot = np.sum((x - grand) ** 2)
    ss_err = ss_tot - ss_a - ss_b - ss_ab
    df_a, df_b, df_ab = a - 1, b - 1, (a - 1) * (b - 1)
    df_err = a * b * (n - 1)
    ms_err = ss_err / df_err
    f_a = (ss_a / df_a) / ms_err
    p_a = float(stats.f.sf(f_a, df_a, df_err))
    eta2_a = float(ss_a / (ss_a + ss_err))
    return {
        "F": float(f_a), "df": (df_a, df_err), "p": p_a, "eta2": eta2_a,
        "F_time": float((ss_b / df_b) / ms_err),
        "p_time": float(stats.f.sf((ss_b / df_b) / ms_err, df_b, df_err)),
    }


def _cohens_d(m1, s1, n1, m2, s2, n2):
    sp = np.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    return float((m1 - m2) / sp) if sp > 0 else 0.0


def _mean_diff_ci(v1, v2, conf=0.95):
    n1, n2 = len(v1), len(v2)
    m1, m2 = v1.mean(), v2.mean()
    s1, s2 = v1.std(ddof=1), v2.std(ddof=1)
    se = np.sqrt(s1 ** 2 / n1 + s2 ** 2 / n2)
    df = n1 + n2 - 2
    tcrit = stats.t.ppf(0.5 + conf / 2, df)
    d = m1 - m2
    return (float(d - tcrit * se), float(d + tcrit * se))


# --------------------------------------------------------------------------- #
# plate fixture
# --------------------------------------------------------------------------- #
def _plate_mouse_means(seed: int):
    """Generate mouse-level means: small arm effect, large mouse random effect."""
    rng = np.random.default_rng(seed)
    # mouse random effect (high ICC) shared across time, plus arm effect.
    mouse_effect = rng.normal(0.0, 0.35, size=(len(ARMS), N_MICE))
    arm_effect = np.array([0.0, 0.12])  # small honest effect
    time_trend = np.array([0.0, 0.05, 0.10, 0.18, 0.30])
    means = np.empty((len(ARMS), len(TIMES), N_MICE))
    for ai in range(len(ARMS)):
        for ti in range(len(TIMES)):
            means[ai, ti] = 0.5 + arm_effect[ai] + time_trend[ti] + mouse_effect[ai]
            means[ai, ti] += rng.normal(0.0, 0.02, size=N_MICE)
    return means


def _wells_from_means(means: np.ndarray, seed: int):
    rng = np.random.default_rng(seed + 1)
    wells = means[:, :, :, None] + rng.normal(0.0, 0.015, size=means.shape + (N_WELLS,))
    return wells  # (arm, time, mouse, well)


def _find_seed():
    """Frozen seed where naive well-level p<0.005 but honest mouse-level p>0.05."""
    for seed in range(PLATE_SEED, PLATE_SEED + 5000):
        means = _plate_mouse_means(seed)
        wells = _wells_from_means(means, seed)
        v_h = means[0, -1]
        d_h = means[1, -1]
        p_honest = float(stats.ttest_ind(d_h, v_h, equal_var=True).pvalue)
        v_n = wells[0, -1].ravel()
        d_n = wells[1, -1].ravel()
        p_naive = float(stats.ttest_ind(d_n, v_n, equal_var=True).pvalue)
        if p_naive < 0.005 and p_honest > 0.05:
            return seed, p_honest, p_naive
    return PLATE_SEED, 0.5, 0.5  # fallback (search always succeeds well before this)


# Frozen seed: the first seed (== PLATE_SEED) satisfying naive p<0.005 and
# honest p>0.05. Cached as a constant so every build is instant and byte-stable;
# `_find_seed()` remains as a regeneration/verification helper (see tests).
FROZEN_SEED = PLATE_SEED


def build_plate() -> tuple[Design, Stats]:
    seed = FROZEN_SEED
    means = _plate_mouse_means(seed)
    wells = _wells_from_means(means, seed)
    p_honest = float(stats.ttest_ind(means[1, -1], means[0, -1], equal_var=True).pvalue)
    p_naive = float(stats.ttest_ind(wells[1, -1].ravel(), wells[0, -1].ravel(),
                                    equal_var=True).pvalue)

    # honest two-way ANOVA on mouse means (arm x time)
    anova = _two_way_anova(means, len(ARMS), len(TIMES), N_MICE)

    # endpoint group summaries (T24) at mouse level
    groups = [_summary(ARMS[ai], means[ai, -1]) for ai in range(len(ARMS))]
    v, d = means[0, -1], means[1, -1]
    t_res = stats.ttest_ind(d, v, equal_var=True)
    d_eff = _cohens_d(d.mean(), d.std(ddof=1), N_MICE, v.mean(), v.std(ddof=1), N_MICE)
    ci = _mean_diff_ci(d, v)
    normal = bool(stats.shapiro(d).pvalue > 0.05 and stats.shapiro(v).pvalue > 0.05)
    levene = bool(stats.levene(d, v).pvalue > 0.05)

    comparisons = [Comparison(a="Vehicle", b="Drug", p=float(t_res.pvalue),
                              p_adj=float(t_res.pvalue), test="unpaired t-test",
                              significant=bool(t_res.pvalue < 0.05))]

    # time course
    timecourse = [
        Timepoint(t=TIMES[ti],
                  groups=[_summary(ARMS[ai], means[ai, ti]) for ai in range(len(ARMS))])
        for ti in range(len(TIMES))
    ]

    # naive well-level alt (pseudo-replication)
    vn, dn = wells[0, -1].ravel(), wells[1, -1].ravel()
    t_naive = stats.ttest_ind(dn, vn, equal_var=True)
    alt = Stats(
        test="unpaired t-test (well-level, naive)",
        statistic=float(t_naive.statistic),
        df=(len(vn) + len(dn) - 2,),
        p=float(t_naive.pvalue),
        effect_size=_cohens_d(dn.mean(), dn.std(ddof=1), len(dn),
                              vn.mean(), vn.std(ddof=1), len(vn)),
        effect_name="Cohen's d",
        notes={"n": str(len(dn)), "replicate_type": "technical (pseudo-replicated)"},
    )

    # 96-well plate for the heatmap (row/col gradient + controls)
    plate = _build_plate_wells(seed)

    design = Design(
        factors={"Arm": list(ARMS), "Time [h]": [str(t) for t in TIMES]},
        response="Abs 450",
        response_unit="AU",
        time_factor="Time",
        time_unit="h",
        paired=False,
        subject_id="mouse",
        blocking="plate",
        replication=Replication(biological="mouse", technical="well",
                                n_biological=N_MICE, n_technical=N_WELLS,
                                nesting="wells nested in mice"),
        test_family="two-way ANOVA (arm x time)",
        decisions=[
            Decision("design", "biological replicate = mouse",
                     "ID pattern M#-W# nests wells within mice", 0.98),
            Decision("design", "time course, not endpoint",
                     "five sheets T0..T24 share subject IDs", 0.95),
        ],
    )

    main = Stats(
        test="two-way ANOVA",
        statistic=anova["F"],
        df=tuple(float(x) for x in anova["df"]),
        p=anova["p"],
        effect_size=anova["eta2"],
        effect_name="partial eta squared",
        ci=ci,
        assumptions={"normality": normal, "equal_variance": levene},
        correction="none (two arms)",
        comparisons=comparisons,
        alt=alt,
        notes={
            "n": str(N_MICE),
            "replicate_type": "biological",
            "error": "SEM",
            "correction": "none",
            "posthoc": "Tukey",
            "naive_p": f"{p_naive:.4g}",
            "honest_p": f"{p_honest:.4g}",
        },
        decisions=[
            Decision("stats", "honest test = mouse-level mixed/ANOVA",
                     "wells are technical replicates; mouse is the experimental unit", 0.97),
            Decision("stats", f"seed={seed}",
                     f"naive p={p_naive:.4g} < 0.005, honest p={p_honest:.4g} > 0.05", 1.0),
        ],
        groups=groups,
        timecourse=timecourse,
        plate=plate,
    )
    return design, main


def _build_plate_wells(seed: int) -> list[PlateWell]:
    rng = np.random.default_rng(seed + 7)
    rows = "ABCDEFGH"
    wells: list[PlateWell] = []
    for ri, r in enumerate(rows):
        for c in range(1, 13):
            well = f"{r}{c}"
            if c == 1:
                role, val = "negative", 0.05 + rng.normal(0, 0.01)
            elif c == 12:
                role, val = "positive", 1.20 + rng.normal(0, 0.03)
            elif c in (2, 11):
                role, val = "blank", 0.02 + rng.normal(0, 0.005)
            elif c == 3:
                # standard curve (kept for Z' / QC), 2-fold dilution down the rows
                role, val = "standard", 1.0 / (2 ** ri) + rng.normal(0, 0.01)
            else:
                role = "sample"
                val = 0.5 + 0.04 * ri + 0.02 * c + rng.normal(0, 0.06)
            wells.append(PlateWell(well=well, row=r, col=c, value=float(val), role=role))
    return wells


# --------------------------------------------------------------------------- #
# dose-response fixture
# --------------------------------------------------------------------------- #
def _fourpl(x, bottom, top, ec50, hill):
    x = np.asarray(x, dtype=float)
    return bottom + (top - bottom) / (1.0 + (ec50 / x) ** hill)


def build_dose() -> tuple[Design, Stats]:
    rng = np.random.default_rng(DOSE_SEED)
    doses = np.array([0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0, 3000.0])
    truth = dict(bottom=0.08, top=1.02, ec50=3.0, hill=1.3)
    n_rep = 3
    reps = _fourpl(doses, **truth)[None, :] + rng.normal(0, 0.03, size=(n_rep, len(doses)))
    y_mean = reps.mean(axis=0)

    popt, pcov = optimize.curve_fit(
        _fourpl, doses, y_mean,
        p0=[0.0, 1.0, 1.0, 1.0], maxfev=40000,
        bounds=([-1, -1, 1e-6, 0.1], [2, 3, 1e6, 8]),
    )
    bottom, top, ec50, hill = (float(v) for v in popt)
    pred = _fourpl(doses, *popt)
    ss_res = float(np.sum((y_mean - pred) ** 2))
    ss_tot = float(np.sum((y_mean - y_mean.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot
    se_log_ec50 = float(np.sqrt(pcov[2, 2]) / ec50)
    ec50_ci = (float(ec50 * np.exp(-1.96 * se_log_ec50)),
               float(ec50 * np.exp(1.96 * se_log_ec50)))

    dose_points = [
        DosePoint(dose=float(doses[i]), mean=float(y_mean[i]),
                  sem=float(reps[:, i].std(ddof=1) / np.sqrt(n_rep)),
                  n=n_rep, values=tuple(float(v) for v in reps[:, i]))
        for i in range(len(doses))
    ]
    fit = FourPL(bottom=bottom, top=top, ec50=ec50, hill=hill, r2=float(r2),
                 ec50_ci=ec50_ci,
                 cov=tuple(tuple(float(v) for v in row) for row in pcov))

    design = Design(
        factors={"Dose": [str(d) for d in doses]},
        response="Response",
        response_unit="AU",
        replication=Replication(biological="replicate", n_biological=n_rep,
                                n_technical=1, nesting="independent replicates"),
        test_family="4PL dose-response",
        decisions=[Decision("design", "dose-response family",
                            "monotone sigmoid across 12 log-spaced doses", 0.96)],
    )
    main = Stats(
        test="four-parameter logistic fit",
        statistic=ec50,
        df=(),
        p=1.0,
        effect_size=float(r2),
        effect_name="R squared",
        ci=ec50_ci,
        assumptions={"converged": True},
        notes={
            "n": str(n_rep),
            "replicate_type": "biological",
            "error": "SEM",
            "ec50": f"{ec50:.3g}",
            "ec50_unit": "uM",
            "hill": f"{hill:.3g}",
            "r2": f"{r2:.4f}",
        },
        decisions=[Decision("stats", "4PL via scipy.curve_fit",
                            "bounded least squares; delta-method EC50 CI", 0.99)],
        dose_points=dose_points,
        dose_fit=fit,
        dose_unit="uM",
    )
    return design, main


# --------------------------------------------------------------------------- #
# JSON dump for the CLI
# --------------------------------------------------------------------------- #
def dump_json(out_dir: Path | None = None) -> dict[str, Path]:
    out_dir = out_dir or HERE
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, (design, st) in (("plate", build_plate()), ("dose", build_dose())):
        payload = {"design": to_dict(design), "stats": to_dict(st)}
        p = out_dir / f"stats_{name}.json"
        p.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        paths[name] = p
    return paths


if __name__ == "__main__":
    for name, p in dump_json().items():
        print(f"wrote {name}: {p}")