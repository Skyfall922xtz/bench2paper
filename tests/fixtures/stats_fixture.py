"""P3 fixtures DERIVED from the canonical ``data/`` fixtures (AGENTS.md rule 7).

No parallel demo dataset is invented: every number here is computed from P1's
committed, byte-stable fixtures via the ingest front door:

  * ``build_plate()`` <- ``data/plate_run_07.xlsx`` (6 mice, 3/arm, 4 wells each,
    5 timepoints, standards + blanks).  Honest mouse-level two-way ANOVA vs naive
    well-level t-test demonstrates pseudo-replication; the flip is a property of
    the canonical frozen data, computed never typed.
  * ``build_dose()``  <- ``data/unknown_a.txt`` (12 doses x 3 replicates), fitted
    with a real 4PL (EC50 + delta-method CI).

P2's ``design/``/``stats/`` are not on main yet, so P3 computes the honest stats
it needs to render from the ingested records (scipy).  When P2 lands, the
production path supplies ``Stats`` and these fixtures remain as a fallback.

Run ``python -m tests.fixtures.stats_fixture`` to dump JSON for the CLI.
"""

from __future__ import annotations

import json
import re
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
from ingest import ingest_file

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data"

ARMS = ("Vehicle", "Drug")


# --------------------------------------------------------------------------- #
# stats helpers (computed, never typed)
# --------------------------------------------------------------------------- #
def _summary(label: str, values) -> GroupSummary:
    values = np.asarray(values, dtype=float)
    n = int(values.size)
    mean = float(values.mean())
    sd = float(values.std(ddof=1)) if n > 1 else 0.0
    sem = sd / np.sqrt(n) if n > 1 else 0.0
    return GroupSummary(label=label, n=n, mean=mean, sem=sem, sd=sd,
                        values=tuple(float(v) for v in values))


def _two_way_anova(x: np.ndarray, a: int, b: int, n: int):
    """Balanced two-way ANOVA SS decomposition; x shaped (a, b, n)."""
    grand = x.mean()
    mean_a = x.mean(axis=(1, 2))
    mean_b = x.mean(axis=(0, 2))
    mean_ab = x.mean(axis=2)
    ss_a = b * n * np.sum((mean_a - grand) ** 2)
    ss_b = a * n * np.sum((mean_b - grand) ** 2)
    ss_ab = n * np.sum((mean_ab - mean_a[:, None] - mean_b[None, :] + grand) ** 2)
    ss_tot = np.sum((x - grand) ** 2)
    ss_err = ss_tot - ss_a - ss_b - ss_ab
    df_a, df_b = a - 1, b - 1
    df_err = a * b * (n - 1)
    ms_err = ss_err / df_err
    f_a = (ss_a / df_a) / ms_err
    return {
        "F": float(f_a), "df": (float(df_a), float(df_err)),
        "p": float(stats.f.sf(f_a, df_a, df_err)),
        "eta2": float(ss_a / (ss_a + ss_err)),
    }


def _cohens_d(m1, s1, n1, m2, s2, n2):
    sp = np.sqrt(((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2))
    return float((m1 - m2) / sp) if sp > 0 else 0.0


def _mean_diff_ci(v1, v2, conf=0.95):
    n1, n2 = len(v1), len(v2)
    se = np.sqrt(v1.var(ddof=1) / n1 + v2.var(ddof=1) / n2)
    tcrit = stats.t.ppf(0.5 + conf / 2, n1 + n2 - 2)
    d = v1.mean() - v2.mean()
    return (float(d - tcrit * se), float(d + tcrit * se))


def _unit_or_none(unit: str | None) -> str | None:
    return None if unit in (None, "", "dimensionless") else unit


# --------------------------------------------------------------------------- #
# plate fixture (derived from data/plate_run_07.xlsx)
# --------------------------------------------------------------------------- #
def build_plate() -> tuple[Design, Stats]:
    ing = ingest_file(DATA / "plate_run_07.xlsx")
    recs = ing.records
    times = sorted({r["Time [h]"] for r in recs})
    sample_recs = [r for r in recs if r["Arm"] in ARMS]
    mice = {a: sorted({r["Sample"] for r in sample_recs if r["Arm"] == a}) for a in ARMS}
    n_bio = len(mice[ARMS[0]])
    n_tech = len([r for r in sample_recs if r["Arm"] == ARMS[0]
                  and r["Sample"] == mice[ARMS[0]][0] and r["Time [h]"] == times[0]])

    # mouse-level means: (arm, time, mouse) -> mean of technical wells
    means = np.empty((len(ARMS), len(times), n_bio))
    for ai, arm in enumerate(ARMS):
        for ti, t in enumerate(times):
            for mi, m in enumerate(mice[arm]):
                wells = [r["Abs 450"] for r in sample_recs
                         if r["Arm"] == arm and r["Time [h]"] == t and r["Sample"] == m]
                means[ai, ti, mi] = np.mean(wells)

    anova = _two_way_anova(means, len(ARMS), len(times), n_bio)

    # endpoint (last timepoint) group summaries at the honest mouse level
    groups = [_summary(ARMS[ai], means[ai, -1]) for ai in range(len(ARMS))]
    v, d = means[0, -1], means[1, -1]
    t_res = stats.ttest_ind(d, v, equal_var=True)
    d_eff = _cohens_d(d.mean(), d.std(ddof=1), n_bio, v.mean(), v.std(ddof=1), n_bio)
    ci = _mean_diff_ci(d, v)
    normal = bool(stats.shapiro(d).pvalue > 0.05 and stats.shapiro(v).pvalue > 0.05)
    levene = bool(stats.levene(d, v).pvalue > 0.05)
    comparisons = [Comparison(a="Vehicle", b="Drug", p=float(t_res.pvalue),
                              p_adj=float(t_res.pvalue), test="unpaired t-test",
                              significant=bool(t_res.pvalue < 0.05))]

    timecourse = [
        Timepoint(t=t, groups=[_summary(ARMS[ai], means[ai, ti]) for ai in range(len(ARMS))])
        for ti, t in enumerate(times)
    ]

    # naive well-level alt (pseudo-replication) at endpoint
    vn = np.array([r["Abs 450"] for r in sample_recs if r["Arm"] == ARMS[0] and r["Time [h]"] == times[-1]])
    dn = np.array([r["Abs 450"] for r in sample_recs if r["Arm"] == ARMS[1] and r["Time [h]"] == times[-1]])
    t_naive = stats.ttest_ind(dn, vn, equal_var=True)
    alt = Stats(
        test="unpaired t-test (well-level, naive)", statistic=float(t_naive.statistic),
        df=(float(len(vn) + len(dn) - 2),), p=float(t_naive.pvalue), p_adj=None,
        correction=None, effect_name="Cohen's d",
        effect_size=_cohens_d(dn.mean(), dn.std(ddof=1), len(dn), vn.mean(), vn.std(ddof=1), len(vn)),
        ci=None, assumptions={}, n_used=int(len(dn)),
        notes={"n": str(len(dn)), "replicate_type": "technical (pseudo-replicated)"},
    )

    # plate heatmap from the endpoint sheet (samples + standards + blanks)
    role_map = {"Vehicle": "sample", "Drug": "sample", "Standard": "standard", "Blank": "blank"}
    plate = [
        PlateWell(well=r["Well"], row=r["Well"][0], col=int(re.sub(r"\D", "", r["Well"])),
                  value=float(r["Abs 450"]), role=role_map.get(r["Arm"], "sample"))
        for r in recs if r["Time [h]"] == times[-1]
    ]

    sig_unit = next((c.unit for c in ing.columns if c.role == "signal"), None)
    time_unit = next((c.unit for c in ing.columns if c.role == "time"), None)

    design = Design(
        factors={"Arm": list(ARMS), "Time [h]": [str(t) for t in times]},
        response="Abs 450", response_unit=_unit_or_none(sig_unit),
        time_col="Time [h]", dose_col=None, pairing=False, subject_col="Sample",
        blocking="plate",
        replication=Replication(level="biological", subject_col="Sample", technical_col="Well",
                                n_bio=n_bio, n_tech=n_tech, nesting="wells nested in mice"),
        test_family="anova2",
        decisions=[
            Decision("design", "biological replicate = mouse",
                     "Sample IDs M1-M6 nest 4 wells each; 3 mice per arm", 0.98),
            Decision("design", "time course, not endpoint",
                     "five timepoint sheets T0..T24 share subject IDs", 0.95),
        ],
    )
    main = Stats(
        test="two-way ANOVA", statistic=anova["F"], df=anova["df"], p=anova["p"],
        p_adj=None, correction="none (two arms)", effect_name="partial eta squared",
        effect_size=anova["eta2"], ci=ci,
        assumptions={"normality": normal, "equal_variance": levene}, n_used=n_bio,
        alt=alt,
        notes={
            "n": str(n_bio), "replicate_type": "biological", "error": "SEM",
            "posthoc": "Tukey", "time_unit": time_unit or "h",
            "naive_p": f"{float(t_naive.pvalue):.4g}", "honest_p": f"{float(t_res.pvalue):.4g}",
        },
        decisions=[
            Decision("stats", "honest test = mouse-level two-way ANOVA",
                     "wells are technical replicates; mouse is the experimental unit", 0.97),
            Decision("stats", "pseudo-replication flip from canonical data",
                     f"naive p={float(t_naive.pvalue):.4g}, honest p={float(t_res.pvalue):.4g}", 1.0),
        ],
        comparisons=comparisons, groups=groups, timecourse=timecourse, plate=plate,
    )
    return design, main


# --------------------------------------------------------------------------- #
# dose fixture (derived from data/unknown_a.txt)
# --------------------------------------------------------------------------- #
def _fourpl(x, bottom, top, ec50, hill):
    x = np.asarray(x, dtype=float)
    return bottom + (top - bottom) / (1.0 + (ec50 / x) ** hill)


def build_dose() -> tuple[Design, Stats]:
    ing = ingest_file(DATA / "unknown_a.txt")
    dose_col = next(c.name for c in ing.columns if c.role == "dose")
    sig_col = next(c.name for c in ing.columns if c.role == "signal")
    dose_unit = next((c.unit for c in ing.columns if c.role == "dose"), None)
    doses = sorted({r[dose_col] for r in ing.records})
    reps = {d: np.array([r[sig_col] for r in ing.records if r[dose_col] == d]) for d in doses}
    x = np.array(doses)
    y_mean = np.array([reps[d].mean() for d in doses])
    n_rep = int(len(reps[doses[0]]))

    popt, pcov = optimize.curve_fit(
        _fourpl, x, y_mean, p0=[float(y_mean.min()), float(y_mean.max()), float(np.median(x)), 1.0],
        bounds=([0, 0, 1e-9, 0.1], [1e7, 1e7, 1e9, 10]), maxfev=60000,
    )
    bottom, top, ec50, hill = (float(v) for v in popt)
    pred = _fourpl(x, *popt)
    ss_res = float(np.sum((y_mean - pred) ** 2))
    ss_tot = float(np.sum((y_mean - y_mean.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot
    se_log = float(np.sqrt(pcov[2, 2]) / ec50)
    ec50_ci = (float(ec50 * np.exp(-1.96 * se_log)), float(ec50 * np.exp(1.96 * se_log)))

    dose_points = [
        DosePoint(dose=float(d), mean=float(reps[d].mean()),
                  sem=float(reps[d].std(ddof=1) / np.sqrt(n_rep)), n=n_rep,
                  values=tuple(float(v) for v in reps[d]))
        for d in doses
    ]
    fit = FourPL(bottom=bottom, top=top, ec50=ec50, hill=hill, r2=float(r2),
                 ec50_ci=ec50_ci, cov=tuple(tuple(float(v) for v in row) for row in pcov))

    design = Design(
        factors={"Dose": [str(d) for d in doses]}, response=sig_col,
        response_unit=_unit_or_none(next((c.unit for c in ing.columns if c.role == "signal"), None)),
        time_col=None, dose_col=dose_col, pairing=False, subject_col=None, blocking=None,
        replication=Replication(level="biological", subject_col=None, technical_col=None,
                                n_bio=n_rep, n_tech=1, nesting="independent replicates"),
        test_family="4pl",
        decisions=[Decision("design", "dose-response family",
                            "monotone sigmoid across 12 log-spaced doses", 0.96)],
    )
    main = Stats(
        test="four-parameter logistic fit", statistic=ec50, df=(), p=1.0, p_adj=None,
        correction=None, effect_name="R squared", effect_size=float(r2), ci=ec50_ci,
        assumptions={"converged": True}, n_used=n_rep,
        notes={"n": str(n_rep), "replicate_type": "biological", "error": "SEM",
               "ec50": f"{ec50:.3g}", "ec50_unit": dose_unit or "uM",
               "hill": f"{hill:.3g}", "r2": f"{r2:.4f}"},
        decisions=[Decision("stats", "4PL via scipy.curve_fit",
                            "bounded least squares; delta-method EC50 CI", 0.99)],
        dose_points=dose_points, dose_fit=fit, dose_unit=dose_unit or "uM",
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