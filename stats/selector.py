from __future__ import annotations

import itertools
import math
import re
from dataclasses import replace

import numpy as np
import pandas as pd
from scipy import optimize, stats
from statsmodels.formula.api import ols
from statsmodels.stats.anova import anova_lm
from statsmodels.stats.multicomp import pairwise_tukeyhsd
from statsmodels.stats.multitest import multipletests

from contracts import Comparison, Decision, Design, DosePoint, FourPL, GroupSummary, PlateWell, Stats, Timepoint
from stats.models import fit_mixed_model

_WELL_ID = re.compile(r"^(?P<subject>.+)-W\d+$", re.IGNORECASE)
_ALPHA = 0.05


def bh_adjust(pvalues: list[float]) -> list[float]:
    if not pvalues:
        return []
    return multipletests(pvalues, alpha=_ALPHA, method="fdr_bh")[1].tolist()


def _clean(frame: pd.DataFrame, design: Design, signal: str) -> pd.DataFrame:
    required = [signal, *design.factors]
    required += [name for name in (design.time_col, design.dose_col, design.blocking, design.replication.subject_col, design.replication.technical_col) if name]
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"Missing analysis columns: {missing}")
    clean = frame.dropna(subset=list(dict.fromkeys(required))).copy()
    clean[signal] = pd.to_numeric(clean[signal], errors="raise")
    clean = clean[np.isfinite(clean[signal])]
    if clean.empty:
        raise ValueError("No finite observations are available")
    return clean


def _stats(
    test: str,
    statistic: float,
    df: str,
    p: float,
    p_adj: float | None,
    correction: str | None,
    effect: tuple[str, float],
    ci: tuple[float, float] | None,
    assumptions: dict[str, bool | float],
    n_used: int,
    notes: list[str],
) -> Stats:
    if df == "NA" or df.startswith("normal;"):
        degrees: tuple[float, ...] = ()
    else:
        degrees = tuple(float(part) for part in df.split(","))
    note_map = dict(item.split("=", 1) for item in notes)
    decisions = [Decision("stats", "test", test, 1.0)]
    decisions.extend(
        Decision("stats", key, "pass" if value else "fail", 1.0)
        for key, value in assumptions.items()
        if isinstance(value, bool)
    )
    return Stats(
        test=test,
        statistic=float(statistic),
        df=degrees,
        p=float(p),
        p_adj=None if p_adj is None else float(p_adj),
        correction=correction,
        effect_name=effect[0],
        effect_size=float(effect[1]),
        ci=None if ci is None else (float(ci[0]), float(ci[1])),
        assumptions=assumptions,
        n_used=n_used,
        notes=note_map,
        decisions=decisions,
    )


def _pass(value: float) -> bool:
    return bool(value >= _ALPHA)


def _cohens_d(left: np.ndarray, right: np.ndarray, equal_var: bool = True) -> float:
    if equal_var:
        denominator = math.sqrt(((len(left) - 1) * left.var(ddof=1) + (len(right) - 1) * right.var(ddof=1)) / (len(left) + len(right) - 2))
    else:
        denominator = math.sqrt((left.var(ddof=1) + right.var(ddof=1)) / 2)
    if denominator == 0:
        if left.mean() == right.mean():
            return 0.0
        raise ValueError("Cohen's d is undefined for zero-variance groups with different means")
    return float((left.mean() - right.mean()) / denominator)


def _difference_ci(left: np.ndarray, right: np.ndarray, equal_var: bool) -> tuple[float, float]:
    difference = float(left.mean() - right.mean())
    if equal_var:
        degrees = len(left) + len(right) - 2
        standard_error = math.sqrt(((len(left) - 1) * left.var(ddof=1) + (len(right) - 1) * right.var(ddof=1)) / degrees * (1 / len(left) + 1 / len(right)))
    else:
        first = left.var(ddof=1) / len(left)
        second = right.var(ddof=1) / len(right)
        degrees = (first + second) ** 2 / (first**2 / (len(left) - 1) + second**2 / (len(right) - 1))
        standard_error = math.sqrt(first + second)
    margin = stats.t.ppf(0.975, degrees) * standard_error
    return difference - margin, difference + margin


def _notes(design: Design, n_used: int, assumptions: dict[str, bool | float], correction: str | None) -> list[str]:
    notes = [
        f"n={n_used}",
        f"replicate={design.replication.level}",
        f"n_bio={design.replication.n_bio}",
        f"n_tech={design.replication.n_tech}",
    ]
    notes.extend(f"{key}={'pass' if value else 'fail'}" for key, value in assumptions.items() if isinstance(value, bool))
    if correction:
        notes.append(f"correction={correction}")
    return notes


def _independent(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    factor = next(iter(design.factors))
    levels = design.factors[factor]
    if len(levels) != 2:
        raise ValueError("Independent two-group selection requires exactly two levels")
    left = frame.loc[frame[factor].astype(str) == levels[0], signal].to_numpy(dtype=float)
    right = frame.loc[frame[factor].astype(str) == levels[1], signal].to_numpy(dtype=float)
    if min(len(left), len(right)) < 2:
        raise ValueError("Each independent group requires at least two observations")
    shapiro_values = [stats.shapiro(group).pvalue for group in (left, right)]
    levene_p = float(stats.levene(left, right, center="median").pvalue)
    normal = all(_pass(value) for value in shapiro_values)
    equal_var = _pass(levene_p)
    assumptions: dict[str, bool | float] = {
        "shapiro": normal,
        "shapiro_p": float(min(shapiro_values)),
        "levene": equal_var,
        "levene_p": levene_p,
    }
    if normal:
        test = stats.ttest_ind(left, right, equal_var=equal_var)
        name = "independent t-test" if equal_var else "Welch t-test"
        degrees = len(left) + len(right) - 2 if equal_var else float(test.df)
        df = str(int(degrees)) if equal_var else f"{degrees:.6g}"
        ci = _difference_ci(left, right, equal_var)
    else:
        test = stats.mannwhitneyu(left, right, alternative="two-sided", method="auto")
        name = "Mann-Whitney U"
        df = "NA"
        ci = _difference_ci(left, right, False)
    return _stats(
        test=name,
        statistic=float(test.statistic),
        df=df,
        p=float(test.pvalue),
        p_adj=float(test.pvalue),
        correction=None,
        effect=("cohens_d", _cohens_d(left, right, equal_var)),
        ci=ci,
        assumptions=assumptions,
        n_used=len(left) + len(right),
        notes=_notes(design, len(left) + len(right), assumptions, None),
    )


def _exact_wilcoxon(differences: np.ndarray) -> tuple[float, float]:
    nonzero = differences[differences != 0]
    if not len(nonzero):
        return 0.0, 1.0
    ranks = stats.rankdata(np.abs(nonzero))
    observed = abs(float(np.sum(np.sign(nonzero) * ranks)))
    positive = float(np.sum(ranks[nonzero > 0]))
    negative = float(np.sum(ranks[nonzero < 0]))
    if len(nonzero) <= 16:
        totals = [abs(float(np.sum(signs * ranks))) for signs in itertools.product((-1, 1), repeat=len(nonzero))]
        return min(positive, negative), float(np.mean(np.asarray(totals) >= observed - 1e-12))
    result = stats.wilcoxon(nonzero, alternative="two-sided", method="approx")
    return float(result.statistic), float(result.pvalue)


def _wilcoxon_location_ci(differences: np.ndarray) -> tuple[float, float]:
    nonzero = differences[differences != 0]
    if not len(nonzero):
        return 0.0, 0.0
    walsh = np.add.outer(nonzero, nonzero)[np.triu_indices(len(nonzero))] / 2
    walsh.sort()
    if len(nonzero) <= 16:
        ranks = stats.rankdata(np.abs(nonzero))
        positive_totals = np.asarray([float(np.sum(signs * ranks)) for signs in itertools.product((-1, 1), repeat=len(nonzero))])
        rank_sum = float(ranks.sum())
        positive_ranks = (rank_sum + positive_totals) / 2
        statistic_distribution = positive_ranks
        values = np.unique(statistic_distribution)
        critical = None
        for value in values:
            if np.mean(statistic_distribution <= value) <= _ALPHA / 2:
                critical = float(value)
            else:
                break
        count = max(1, int(math.ceil(critical))) if critical is not None else 1
    else:
        count = len(nonzero)
        mean = count * (count + 1) / 4
        deviation = math.sqrt(count * (count + 1) * (2 * count + 1) / 24)
        critical = max(0, int(math.floor(mean + stats.norm.ppf((1 - _ALPHA) / 2) * deviation)))
        count = critical + 1
    if count * 2 >= len(walsh):
        location = float(np.median(walsh))
        return location, location
    lower, upper = float(walsh[count - 1]), float(walsh[-count])
    if lower > upper:
        raise ValueError(f"Invalid Hodges-Lehmann interval: ({lower}, {upper})")
    return lower, upper


def _paired(frame: pd.DataFrame, design: Design, signal: str, force_nonparametric: bool = False) -> Stats:
    factor = next(iter(design.factors))
    subject = design.replication.subject_col
    if subject is None:
        raise ValueError("Paired analysis requires subject IDs")
    levels = design.factors[factor]
    wide = frame.pivot_table(index=subject, columns=factor, values=signal, aggfunc="mean").dropna(subset=levels)
    left = wide[levels[0]].to_numpy(dtype=float)
    right = wide[levels[1]].to_numpy(dtype=float)
    if len(left) < 2:
        raise ValueError("Paired analysis requires at least two complete pairs")
    differences = right - left
    shapiro_p = float(stats.shapiro(differences).pvalue)
    normal = _pass(shapiro_p)
    assumptions: dict[str, bool | float] = {"shapiro_differences": normal, "shapiro_p": shapiro_p}
    if normal and not force_nonparametric:
        result = stats.ttest_rel(right, left)
        name = "paired t-test"
        df = str(len(differences) - 1)
        ci = stats.t.interval(0.95, len(differences) - 1, loc=differences.mean(), scale=stats.sem(differences))
        statistic = float(result.statistic)
        pvalue = float(result.pvalue)
    else:
        statistic, pvalue = _exact_wilcoxon(differences)
        name = "Wilcoxon signed-rank"
        df = str(len(differences))
        ci = _wilcoxon_location_ci(differences)
    denominator = float(differences.std(ddof=1))
    if denominator == 0 and differences.mean() != 0:
        raise ValueError("Cohen's dz is undefined for zero-variance differences")
    effect = 0.0 if denominator == 0 else float(differences.mean() / denominator)
    return _stats(name, statistic, df, pvalue, pvalue, None, ("cohens_dz", effect), (float(ci[0]), float(ci[1])), assumptions, len(differences), notes=_notes(design, len(differences), assumptions, None))


def _groups(frame: pd.DataFrame, design: Design, signal: str) -> list[np.ndarray]:
    factor = next(iter(design.factors))
    return [frame.loc[frame[factor].astype(str) == level, signal].to_numpy(dtype=float) for level in design.factors[factor]]


def _eta_ci(statistic: float, numerator_df: float, denominator_df: float, scale: float) -> tuple[float, float]:
    if not np.isfinite(statistic) or statistic <= 0:
        return (1.0, 1.0) if math.isinf(statistic) else (0.0, 0.0)

    def noncentrality(probability: float) -> float:
        central_cdf = float(stats.ncf.cdf(statistic, numerator_df, denominator_df, 0.0))
        if probability >= central_cdf:
            return 0.0
        upper = max(1.0, float(scale))
        while stats.ncf.cdf(statistic, numerator_df, denominator_df, upper) > probability:
            upper *= 2
            if upper > 1e12:
                raise ValueError("Could not bracket the noncentrality confidence limit")
        return float(optimize.brentq(lambda value: stats.ncf.cdf(statistic, numerator_df, denominator_df, value) - probability, 0.0, upper))

    lower = noncentrality(0.975) / scale
    upper = noncentrality(0.025) / scale
    return lower / (1 + lower), upper / (1 + upper)


def _kruskal_ci(groups: list[np.ndarray]) -> tuple[float, float]:
    rng = np.random.default_rng(0)
    n_used = sum(map(len, groups))
    effects = []
    for _ in range(3999):
        resampled = [rng.choice(group, size=len(group), replace=True) for group in groups]
        statistic = float(stats.kruskal(*resampled).statistic)
        effects.append(statistic / (n_used - 1))
    return float(np.quantile(effects, 0.025)), float(np.quantile(effects, 0.975))


def _omnibus(frame: pd.DataFrame, design: Design, signal: str, force_nonparametric: bool = False) -> tuple[Stats, bool]:
    groups = _groups(frame, design, signal)
    if len(groups) < 2 or any(len(group) < 2 for group in groups):
        raise ValueError("Omnibus analysis requires at least two observations per group")
    residuals = np.concatenate([group - group.mean() for group in groups])
    shapiro_p = float(stats.shapiro(residuals).pvalue)
    levene_p = float(stats.levene(*groups, center="median").pvalue)
    normal = _pass(shapiro_p)
    variance = _pass(levene_p)
    assumptions: dict[str, bool | float] = {
        "shapiro_residuals": normal,
        "shapiro_p": shapiro_p,
        "levene": variance,
        "levene_p": levene_p,
    }
    n_used = sum(map(len, groups))
    correction = "BH" if len(groups) > 2 else None
    if normal and variance and not force_nonparametric:
        result = stats.f_oneway(*groups)
        grand_mean = np.concatenate(groups).mean()
        between = sum(len(group) * (group.mean() - grand_mean) ** 2 for group in groups)
        total = sum(np.sum((group - grand_mean) ** 2) for group in groups)
        effect = float(between / total)
        name = "one-way ANOVA"
        df = f"{len(groups) - 1},{n_used - len(groups)}"
        ci = _eta_ci(float(result.statistic), len(groups) - 1, n_used - len(groups), n_used)
    else:
        result = stats.kruskal(*groups)
        effect = float(result.statistic / (n_used - 1))
        name = "Kruskal-Wallis"
        df = str(len(groups) - 1)
        ci = _kruskal_ci(groups)
    return _stats(name, float(result.statistic), df, float(result.pvalue), float(result.pvalue), correction, ("eta_squared", effect), ci, assumptions, n_used, notes=_notes(design, n_used, assumptions, correction)), normal and variance and not force_nonparametric


def _q(name: str) -> str:
    return 'Q("' + name.replace("\\", "\\\\").replace('"', '\\"') + '")'


def _c(name: str, reference: object) -> str:
    literal = '"' + str(reference).replace("\\", "\\\\").replace('"', '\\"') + '"'
    return f"C({_q(name)}, Treatment(reference={literal}))"


def _two_way(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    first, second = list(design.factors)[:2]
    formula = f"{_q(signal)} ~ C({_q(first)}) * C({_q(second)})"
    fit = ols(formula, data=frame).fit()
    table = anova_lm(fit, typ=2)
    term = f"C({_q(first)}):C({_q(second)})"
    row = table.loc[term]
    residuals = fit.resid.to_numpy()
    cells = [group[signal].to_numpy(dtype=float) for _, group in frame.groupby([first, second], observed=True)]
    shapiro_p = float(stats.shapiro(residuals).pvalue)
    levene_p = float(stats.levene(*cells, center="median").pvalue)
    assumptions: dict[str, bool | float] = {
        "shapiro_residuals": _pass(shapiro_p),
        "shapiro_p": shapiro_p,
        "levene": _pass(levene_p),
        "levene_p": levene_p,
    }
    effect = float(row["sum_sq"] / (row["sum_sq"] + table.loc["Residual", "sum_sq"]))
    ci = _eta_ci(float(row["F"]), float(row["df"]), float(table.loc["Residual", "df"]), float(table.loc["Residual", "df"]))
    return _stats(
        "two-way ANOVA (interaction)",
        float(row["F"]),
        f"{int(row['df'])},{int(table.loc['Residual', 'df'])}",
        float(row["PR(>F)"]),
        float(row["PR(>F)"]),
        None,
        ("partial_eta_squared", effect),
        ci,
        assumptions,
        len(frame),
        notes=_notes(design, len(frame), assumptions, None),
    )


def _subjects(frame: pd.DataFrame, design: Design) -> pd.Series:
    column = design.replication.subject_col
    if column is None:
        raise ValueError("Repeated analysis requires subject IDs")
    values = frame[column].astype(str)
    if column == design.replication.technical_col:
        extracted = values.str.extract(_WELL_ID, expand=False)
        values = extracted.fillna(values)
    return values


def _repeated(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    categorical = [*design.factors, *[name for name in (design.time_col, design.blocking) if name]]
    model_frame = frame.copy()
    for name in categorical:
        model_frame[name] = model_frame[name].astype(str)
    terms = []
    time_levels: list[str] = []
    if design.time_col:
        time_levels = list(dict.fromkeys(model_frame[design.time_col]))
        terms.append(_c(design.time_col, time_levels[0]))
    terms.extend(_c(name, design.factors[name][0]) for name in design.factors)
    if design.blocking:
        block_levels = list(dict.fromkeys(model_frame[design.blocking]))
        terms.append(_c(design.blocking, block_levels[0]))
    formula = f"{_q(signal)} ~ " + (" * " if design.time_col else " + ").join(terms)
    effect_term = None
    for name in design.factors:
        if len(design.factors[name]) > 1:
            effect_term = f"{_c(name, design.factors[name][0])}[T.{design.factors[name][1]}]"
            break
    if effect_term is None and len(time_levels) > 1:
        effect_term = f"{_c(design.time_col, time_levels[0])}[T.{time_levels[-1]}]"
    if effect_term is None:
        raise ValueError("Repeated analysis requires a between-subject or time effect")
    subjects = _subjects(model_frame, design)
    fitted = fit_mixed_model(model_frame, signal, subjects, formula, effect_term)
    assumptions: dict[str, bool | float] = {
        "icc": fitted.icc,
        "shapiro_residuals": _pass(fitted.residual_shapiro_p),
        "shapiro_p": fitted.residual_shapiro_p,
    }
    standard_deviation = fitted.total_sd
    effect = fitted.estimate / standard_deviation
    ci = fitted.ci[0] / standard_deviation, fitted.ci[1] / standard_deviation
    notes = _notes(design, len(frame), assumptions, None) + [
        f"icc={fitted.icc:.6g}",
        f"df=normal; {subjects.nunique()} subject clusters",
        "unit=subject",
        "standardization=total_sd",
        "convergence=pass",
        "inference=asymptotic",
    ]
    return _stats("mixed linear model", fitted.statistic, f"normal; {subjects.nunique()} subject clusters", fitted.p, fitted.p, None, ("cohens_d_total", effect), ci, assumptions, len(frame), notes=notes)


def _four_pl(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    dose_col = design.dose_col
    if dose_col is None:
        raise ValueError("Dose-response analysis requires a dose column")
    dose = pd.to_numeric(frame[dose_col], errors="raise").to_numpy(dtype=float)
    signal_values = frame[signal].to_numpy(dtype=float)
    if len(dose) < 5 or np.any(dose < 0) or np.unique(dose).size < 4:
        raise ValueError("Four-parameter logistic regression requires at least four distinct nonnegative doses")

    def model(x: np.ndarray, bottom: float, top: float, ec50: float, hill: float) -> np.ndarray:
        return bottom + (top - bottom) / (1 + (x / ec50) ** hill)

    parameters, covariance = optimize.curve_fit(model, dose, signal_values, p0=(signal_values.min(), signal_values.max(), np.median(dose[dose > 0]) if np.any(dose > 0) else 1.0, 1.0), bounds=([-np.inf, 0, 1e-12, 0.01], [np.inf, np.inf, np.inf, 20]), maxfev=100000)
    residuals = signal_values - model(dose, *parameters)
    sse = float(np.sum(residuals**2))
    sst = float(np.sum((signal_values - signal_values.mean()) ** 2))
    degrees = len(dose) - 4
    statistic = ((sst - sse) / 3) / (sse / degrees) if sse else float(np.finfo(float).max)
    pvalue = float(stats.f.sf(statistic, 3, degrees))
    ec50 = float(parameters[2])
    margin = stats.t.ppf(0.975, degrees) * math.sqrt(covariance[2, 2]) / ec50
    limits = np.finfo(float).tiny, np.finfo(float).max
    ci = (
        float(np.exp(max(math.log(limits[0]), math.log(ec50) - margin))),
        float(np.exp(min(math.log(limits[1]), math.log(ec50) + margin))),
    )
    shapiro_p = float(stats.shapiro(residuals).pvalue)
    assumptions: dict[str, bool | float] = {"shapiro_residuals": _pass(shapiro_p), "shapiro_p": shapiro_p}
    result = _stats("four-parameter logistic regression", statistic, f"3,{degrees}", pvalue, pvalue, None, ("ec50", ec50), ci, assumptions, len(dose), notes=_notes(design, len(dose), assumptions, None))
    sign_change = np.diag([1.0, 1.0, 1.0, -1.0])
    dose_fit = FourPL(
        bottom=float(parameters[0]),
        top=float(parameters[1]),
        ec50=ec50,
        hill=-float(parameters[3]),
        r2=float(1 - sse / sst) if sst else 1.0,
        ec50_ci=ci,
        cov=tuple(tuple(float(value) for value in row) for row in sign_change @ covariance @ sign_change),
    )
    return replace(result, dose_fit=dose_fit, dose_points=_dose_points(frame, design, signal))


def _group_summaries(frame: pd.DataFrame, design: Design, signal: str) -> list[GroupSummary]:
    if not design.factors:
        return []
    factor = next(iter(design.factors))
    values = frame
    if design.subject_col:
        values = frame.groupby([factor, design.subject_col], as_index=False, observed=True)[signal].mean()
    summaries = []
    for level in design.factors[factor]:
        group = values.loc[values[factor].astype(str) == level, signal].to_numpy(dtype=float)
        if not len(group):
            continue
        sd = float(group.std(ddof=1)) if len(group) > 1 else 0.0
        summaries.append(GroupSummary(label=level, n=len(group), mean=float(group.mean()), sem=sd / math.sqrt(len(group)), sd=sd, values=tuple(float(value) for value in group)))
    return summaries


def _dose_points(frame: pd.DataFrame, design: Design, signal: str) -> list[DosePoint]:
    if design.dose_col is None:
        return []
    points = []
    for dose, group in frame.groupby(design.dose_col, sort=True):
        values = group[signal].to_numpy(dtype=float)
        sd = float(values.std(ddof=1)) if len(values) > 1 else 0.0
        points.append(DosePoint(dose=float(dose), mean=float(values.mean()), sem=sd / math.sqrt(len(values)), n=len(values), values=tuple(float(value) for value in values)))
    return points


def _plate_wells(frame: pd.DataFrame, design: Design, signal: str) -> list[PlateWell]:
    well_col = design.replication.technical_col
    if well_col is None and "Well" in frame:
        well_col = "Well"
    if well_col is None or well_col not in frame:
        return []
    factor = next(iter(design.factors), None)
    role_by_label = {
        "standard": "standard", "std": "standard", "blank": "blank",
        "positive": "positive", "negative": "negative",
    }
    wells = []
    for _, row in frame.iterrows():
        well = str(row[well_col])
        match = re.match(r"^([A-Za-z]+)(\d+)$", well)
        label = str(row[factor]).strip().casefold() if factor else ""
        role = role_by_label.get(label, "sample")
        wells.append(PlateWell(well=well, row=match.group(1) if match else well, col=int(match.group(2)) if match else 0, value=float(row[signal]), role=role))
    return wells


def build_plate_payload(frame: pd.DataFrame, design: Design, signal: str) -> list[PlateWell]:
    return _plate_wells(frame, design, signal)


def _populate_payloads(result: Stats, frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    timecourse = []
    if design.time_col:
        times = list(frame[design.time_col].dropna().unique())
        try:
            times.sort(key=float)
        except (TypeError, ValueError):
            times.sort(key=str)
        for index, time in enumerate(times):
            group = frame.loc[frame[design.time_col] == time]
            try:
                numeric_time = float(time)
            except (TypeError, ValueError):
                numeric_time = float(index)
            timecourse.append(Timepoint(t=numeric_time, groups=_group_summaries(group, design, signal)))
    return replace(
        result,
        groups=_group_summaries(frame, design, signal),
        timecourse=timecourse,
        plate=_plate_wells(frame, design, signal),
        dose_points=_dose_points(frame, design, signal),
    )


def select_test(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    clean = _clean(frame, design, signal)
    family = design.test_family
    if not design.factors and family in {"t2", "paired_t", "wilcoxon", "anova", "kruskal", "anova2"}:
        raise ValueError(
            "Unsupported design: zero-factor time-series trace has no group comparison; "
            "select a signal with a categorical factor or use trace visualization."
        )
    if family == "t2":
        result = _independent(clean, design, signal)
    elif family in {"paired_t", "wilcoxon"}:
        result = _paired(clean, design, signal, force_nonparametric=family == "wilcoxon")
    elif family in {"anova", "kruskal"}:
        result = _omnibus(clean, design, signal, force_nonparametric=family == "kruskal")[0]
    elif family == "anova2":
        result = _two_way(clean, design, signal)
    elif family in {"rm_anova", "mixedlm"}:
        result = _repeated(clean, design, signal)
    elif family == "4pl":
        result = _four_pl(clean, design, signal)
    else:
        raise ValueError(f"Unsupported test family: {family}")
    result = _populate_payloads(result, clean, design, signal)
    if family in {"anova", "kruskal"}:
        factor = next(iter(design.factors))
        labels = design.factors[factor]
        comparisons = []
        for contrast, (left, right) in zip(pairwise_tests(clean, design, signal), itertools.combinations(labels, 2), strict=True):
            comparisons.append(Comparison(a=left, b=right, p=contrast.p, p_adj=contrast.p_adj, test=contrast.test, significant=bool(contrast.p_adj is not None and contrast.p_adj < _ALPHA)))
        result = replace(result, comparisons=comparisons)
    return result


def pseudoreplication_comparison(frame: pd.DataFrame, design: Design, signal: str) -> Stats:
    clean = _clean(frame, design, signal)
    if design.test_family != "mixedlm" or len(design.factors) != 1:
        raise ValueError("Pseudoreplication comparison requires one between-subject factor and technical replication")
    factor = next(iter(design.factors))
    levels = design.factors[factor]
    if len(levels) != 2:
        raise ValueError("Pseudoreplication comparison requires exactly two arms")
    left = clean.loc[clean[factor].astype(str) == levels[0], signal].to_numpy(dtype=float)
    right = clean.loc[clean[factor].astype(str) == levels[1], signal].to_numpy(dtype=float)
    naive_test = stats.ttest_ind(right, left, equal_var=False)
    naive_assumptions: dict[str, bool | float] = {"well_level": True, "subject_clusters": False}
    naive = _stats(
        test="naive well-level Welch t-test",
        statistic=float(naive_test.statistic),
        df=f"{float(naive_test.df):.6g}",
        p=float(naive_test.pvalue),
        p_adj=float(naive_test.pvalue),
        correction=None,
        effect=("cohens_d", _cohens_d(right, left, equal_var=False)),
        ci=_difference_ci(right, left, equal_var=False),
        assumptions=naive_assumptions,
        n_used=len(clean),
        notes=_notes(design, len(clean), naive_assumptions, None) + ["unit=well"],
    )
    honest = select_test(clean, design, signal)
    naive = _populate_payloads(naive, clean, design, signal)
    subjects_per_arm = clean.assign(_subject=_subjects(clean, design)).groupby(factor)["_subject"].nunique()
    notes = dict(honest.notes)
    notes.update(
        unit="subject",
        subjects_per_arm=";".join(f"{level}:{int(subjects_per_arm[level])}" for level in levels),
    )
    return replace(honest, alt=naive, notes=notes)


def _dunn(left_indices: np.ndarray, right_indices: np.ndarray, all_values: np.ndarray) -> tuple[float, float]:
    ranks = stats.rankdata(all_values)
    n = len(ranks)
    left_ranks = ranks[left_indices]
    right_ranks = ranks[right_indices]
    _, tie_counts = np.unique(all_values, return_counts=True)
    tie_term = np.sum(tie_counts**3 - tie_counts) / (12 * (n - 1))
    denominator = math.sqrt((n * (n + 1) / 12 - tie_term) * (1 / len(left_indices) + 1 / len(right_indices)))
    statistic = float((left_ranks.mean() - right_ranks.mean()) / denominator)
    return statistic, float(2 * stats.norm.sf(abs(statistic)))


def pairwise_tests(frame: pd.DataFrame, design: Design, signal: str) -> list[Stats]:
    clean = _clean(frame, design, signal)
    groups = _groups(clean, design, signal)
    if len(groups) < 3:
        raise ValueError("Post-hoc tests require at least three groups")
    factor = next(iter(design.factors))
    labels = design.factors[factor]
    pairs = list(itertools.combinations(range(len(groups)), 2))
    omnibus, parametric = _omnibus(clean, design, signal, force_nonparametric=design.test_family == "kruskal")
    if parametric:
        tukey = pairwise_tukeyhsd(clean[signal].to_numpy(), clean[factor].astype(str).to_numpy())
        internal_pairs = list(itertools.combinations(range(len(tukey.groupsunique)), 2))
        pvalue_by_labels = {tuple(sorted((str(tukey.groupsunique[left]), str(tukey.groupsunique[right])))): float(tukey.pvalues[index]) for index, (left, right) in enumerate(internal_pairs)}
        ci_by_labels = {tuple(sorted((str(tukey.groupsunique[left]), str(tukey.groupsunique[right])))): (float(tukey.confint[index, 0]), float(tukey.confint[index, 1])) for index, (left, right) in enumerate(internal_pairs)}
        pvalues = np.asarray([pvalue_by_labels[tuple(sorted((labels[left], labels[right])))] for left, right in pairs])
        test_name = "Tukey HSD"
        cis = [ci_by_labels[tuple(sorted((labels[left], labels[right])))] for left, right in pairs]
    else:
        joined = np.concatenate(groups)
        positions = []
        offset = 0
        for group in groups:
            positions.append(np.arange(offset, offset + len(group)))
            offset += len(group)
        pvalues = []
        statistics = []
        for left_index, right_index in pairs:
            statistic, pvalue = _dunn(positions[left_index], positions[right_index], joined)
            statistics.append(statistic)
            pvalues.append(pvalue)
        pvalues = np.asarray(pvalues)
        test_name = "Dunn"
        cis = None
    if parametric:
        adjusted = pvalues
        correction = "Tukey"
    else:
        adjusted = np.asarray(bh_adjust(pvalues.tolist()))
        correction = "BH"
    results = []
    for index, (left_index, right_index) in enumerate(pairs):
        left, right = groups[left_index], groups[right_index]
        difference = float(left.mean() - right.mean())
        if cis is not None:
            ci = cis[index]
        else:
            margin = stats.norm.ppf(0.975) * math.sqrt(left.var(ddof=1) / len(left) + right.var(ddof=1) / len(right))
            ci = difference - margin, difference + margin
        results.append(_stats(test_name, float(stats.studentized_range.isf(pvalues[index], len(groups), len(clean) - len(groups))) if parametric else float(statistics[index]), "NA", float(pvalues[index]), float(adjusted[index]), correction, ("cohens_d", _cohens_d(left, right)), ci, omnibus.assumptions, len(left) + len(right), notes=_notes(design, len(left) + len(right), omnibus.assumptions, correction)))
    return results
