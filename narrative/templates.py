"""Journal-voice narrative, generated deterministically from Design + Stats.

No LLM in this path: every sentence is a template with slots filled from the
frozen contracts.  The same inputs always yield the same prose.

The templates are written against the canonical ``Stats`` that P2 emits:

* a mixed model reports a **z** statistic with no degrees of freedom;
* a 4PL is an estimation: its numbers (EC50, CI, Hill slope, R²) live in
  ``Stats.dose_fit``.  ``Stats.statistic`` there is an omnibus F and must never
  be printed as an EC50, nor ``effect_size`` as an R²;
* ``assumptions`` mixes boolean checks with numeric diagnostics (ICC, p values):
  only booleans are "satisfied/violated", numbers are reported as values;
* ``Stats.n_used`` counts **observations** (for a nested design that is
  subjects x technical replicates), so it is never printed as the biological n.
  The printed n is the per-group count that is actually plotted, and the
  replicate type comes from ``Design.replication`` -- it is never assumed.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from contracts import ComplianceCheck, Design, Figure, Report, Stats
from viz.renderers import (
    canonical_kind,
    format_p,
    is_finite_number as _is_number,
    n_text,
    plotted_n,
    pretty_unit,
    replicate_nouns,
    split_column,
    unit_label,
)

_EFFECT_NAMES = {
    "cohens_d": "Cohen's d",
    "hedges_g": "Hedges' g",
    "partial_eta_squared": "partial η²",
    "eta_squared": "η²",
    "icc": "ICC",
    "ec50": "EC50",
    "r": "r",
    "r_squared": "R²",
}
_SD_QUALIFIER = {
    "total": "total SD",
    "residual": "residual SD",
    "pooled": "pooled SD",
    "within": "within-group SD",
    "average": "average SD",
}
_CHECK_LABELS = {
    "shapiro_residuals": "Shapiro–Wilk on residuals",
    "shapiro_p": "Shapiro–Wilk p",
    "levene": "Levene",
    "levene_p": "Levene p",
    "icc": "ICC",
    "normality": "normality (Shapiro–Wilk)",
    "equal_variance": "equal variance (Levene)",
    "converged": "convergence",
}
# Known checks: label, phrase when the check passes, phrase when it fails.  The
# outcome is stated in plain words; a p value is evidence, not an outcome.
_CHECKS = {
    "shapiro_residuals": ("Shapiro–Wilk on residuals", "normality not rejected", "normality rejected"),
    "normality": ("Shapiro–Wilk", "normality not rejected", "normality rejected"),
    "levene": ("Levene", "equal variances not rejected", "equal variances rejected"),
    "equal_variance": ("Levene", "equal variances not rejected", "equal variances rejected"),
    "converged": ("Model fit", "converged", "did not converge"),
}


# --------------------------------------------------------------------------- #
# number / name formatting
# --------------------------------------------------------------------------- #
def _num(x, fmt: str = ".3g") -> str:
    """Format a number with a typographic minus sign."""
    return format(x, fmt).replace("-", "−")


def _p_text(p) -> str:
    """Exact-p formatting for an optional p value."""
    return format_p(p)


def _effect_name(name: str | None) -> str:
    """``cohens_d_total -> "Cohen's d (total SD)"``; unknown names are de-snaked."""
    key = (name or "").strip().lower()
    if key in _EFFECT_NAMES:
        return _EFFECT_NAMES[key]
    m = re.fullmatch(r"(cohens_d|hedges_g)_?(total|residual|pooled|within|average)(?:_?sd)?", key)
    if m:
        base = "Cohen's d" if m.group(1) == "cohens_d" else "Hedges' g"
        return f"{base} ({_SD_QUALIFIER[m.group(2)]})"
    return (name or "effect size").replace("_", " ")


def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def _honest_p(stats: Stats) -> float | None:
    """The honest p that the pseudo-replication note contrasts with the naive one."""
    if stats.comparisons:
        return stats.comparisons[0].p_adj
    return stats.p


# --------------------------------------------------------------------------- #
# statistics clauses
# --------------------------------------------------------------------------- #
def _fit_clause(stats: Stats, include_r2: bool = True) -> str:
    """4PL estimates from ``dose_fit`` -- never from ``statistic``/``effect_size``."""
    fit = stats.dose_fit
    lo, hi = fit.ec50_ci
    unit = pretty_unit(stats.dose_unit)
    clause = f"EC50 = {_num(fit.ec50)} {unit}".strip()
    clause += f" (95% CI {_num(lo)}–{_num(hi)}), Hill slope = {_num(fit.hill)}"
    if include_r2:
        clause += f", R² = {fit.r2:.4f}"
    return clause


def _stat_string(stats: Stats) -> str:
    """e.g. ``F(1,28) = 9.43, p=0.00472`` / ``z = 1.28, p=0.202``."""
    if stats.dose_fit is not None:
        return _fit_clause(stats)
    name = (stats.test or "").lower()
    p = _p_text(stats.p)
    stat = _num(stats.statistic) if _is_number(stats.statistic) else str(stats.statistic)
    if "mixed" in name:
        # statsmodels MixedLM contrast with use_t=False -> a z statistic, no df.
        return f"z = {stat}, {p}"
    if "anova" in name:
        sym = "F"
    elif "kruskal" in name:
        sym = "H"
    elif "mann" in name:
        sym = "U"
    elif "wilcoxon" in name:
        sym = "W"
    elif "t-test" in name or "t test" in name or "welch" in name or "student" in name:
        sym = "t"
    else:
        sym = "statistic"
    dfs = [f"{d:g}" for d in (stats.df or ()) if _is_number(d)]
    df = "(" + ",".join(dfs) + ")" if dfs else ""
    return f"{sym}{df} = {stat}, {p}"


def _effect_sentence(stats: Stats) -> str | None:
    """``Stats.ci`` is always the confidence interval of ``effect_size``."""
    if not stats.effect_name or not _is_number(stats.effect_size):
        return None
    text = f"The effect size was {_effect_name(stats.effect_name)} = {_num(stats.effect_size)}"
    if stats.ci is not None and all(_is_number(v) for v in stats.ci):
        text += f" (95% CI {_num(stats.ci[0])} to {_num(stats.ci[1])})"
    return text + "."


def _related_p(check: str, assumptions: dict):
    """The p value that evidences ``check``: ``<check>_p`` or ``<prefix>_p``
    (``shapiro_residuals`` is evidenced by ``shapiro_p``)."""
    for base in (check, check.split("_")[0]):
        for key, val in assumptions.items():
            if key.endswith("_p") and key[:-2] == base and _is_number(val):
                return val
    return None


def _evidences_a_check(base: str, assumptions: dict) -> bool:
    return any(isinstance(v, bool) and (k == base or k.split("_")[0] == base)
               for k, v in assumptions.items())


def _assumption_sentence(stats: Stats) -> str | None:
    """Booleans are checks and numbers are diagnostics; the two are never merged.

    A numeric p value or ICC is never reported as "satisfied".  A ``<check>_p``
    entry is rendered as evidence for its check -- e.g. "Shapiro–Wilk on
    residuals p=0.54, normality not rejected" -- rather than as a second outcome.
    """
    items: list[str] = []
    for key, val in stats.assumptions.items():
        label = _CHECK_LABELS.get(key, str(key).replace("_", " "))
        if isinstance(val, bool):
            name, passed, failed = _CHECKS.get(key, (label, "satisfied", "violated"))
            p_val = _related_p(key, stats.assumptions)
            outcome = passed if val else failed
            if p_val is not None:
                items.append(f"{name} p={p_val:.2g}, {outcome}")
            else:
                items.append(f"{name}: {outcome}")
        elif key.endswith("_p") and _evidences_a_check(key[:-2], stats.assumptions):
            continue
        elif _is_number(val):
            items.append(f"{label} = {val:.2g}")
    return f"Assumption checks: {'; '.join(items)}." if items else None


# --------------------------------------------------------------------------- #
# replication clauses
# --------------------------------------------------------------------------- #
def _n_phrase(design: Design, stats: Stats, ns, what: str = "per group") -> str:
    """e.g. ``n = 3 subjects per group; 4 technical wells per subject``."""
    r = replicate_nouns(design, stats)
    n = n_text(ns)
    if r["nested"]:
        return (f"n = {n} {r['units']} {what}; "
                f"{r['n_tech']} technical {r['techs']} per {r['unit']}")
    level = f"{r['level']} " if r["level"] else ""
    return f"n = {n} {level}{r['units']} {what}"


def _design_sentence(design: Design, r: dict) -> str:
    parts = [f"{name} ({', '.join(map(str, levels))})" for name, levels in design.factors.items()]
    if parts:
        factors = "; ".join(parts)
    elif design.dose_col:
        factors = "the recorded dose series"
    else:
        factors = "the recorded factors"
    if r["nested"]:
        tail = f"with {r['n_tech']} technical {r['techs']} nested within each {r['unit']}"
    elif design.pairing:
        tail = f"with repeated observations per {r['unit']}"
    elif design.replication.subject_col:
        tail = f"with {design.replication.subject_col} identifying each {r['unit']}"
    else:
        tail = "with independent observations"
    return f"The design comprised {factors}, {tail}"


def _pseudo_sentence(stats: Stats, r: dict) -> str:
    naive, honest = _p_text(stats.alt.p), _p_text(_honest_p(stats))
    if r["nested"]:
        return (f"A naive analysis treating {r['techs']} as independent replicates gave "
                f"{naive}; the {r['unit']}-level model gave {honest}, avoiding "
                f"pseudo-replication.")
    return (f"A naive analysis gave {naive}; the honest analysis gave {honest}, "
            f"avoiding pseudo-replication.")


# --------------------------------------------------------------------------- #
# methods / results
# --------------------------------------------------------------------------- #
def methods_paragraph(design: Design, stats: Stats) -> str:
    r = replicate_nouns(design, stats)
    if stats.dose_fit is not None:
        ns = plotted_n(stats, "4pl") or (stats.n_used,)
        sentences = [f"Dose–response data are mean ± SEM "
                     f"({_n_phrase(design, stats, ns, 'per dose level')})."]
    else:
        ns = plotted_n(stats, "box") or plotted_n(stats, "line") or (stats.n_used,)
        sentences = [f"Data are mean ± SEM ({_n_phrase(design, stats, ns)})."]
    sentences.append(_design_sentence(design, r) + ".")

    if stats.dose_fit is not None:
        sentences.append(f"Data were fitted with {_article(stats.test)} {stats.test}: "
                         f"{_fit_clause(stats)}.")
    else:
        name = stats.test or "test"
        if "(" in name:
            test = f"Comparisons used {name}, with {_stat_string(stats)}"
        else:
            test = f"Comparisons used {_article(name)} {name} ({_stat_string(stats)})"
        if r["nested"]:
            test += f", with {r['units']} as the unit of replication"
        sentences.append(test + ".")
        if r["nested"] and stats.n_used and r["n_bio"]:
            sentences.append(f"The model used all {stats.n_used} observations "
                             f"from {r['n_bio']} {r['units']}.")
        effect = _effect_sentence(stats)
        if effect:
            sentences.append(effect)
        assumptions = _assumption_sentence(stats)
        if assumptions:
            sentences.append(assumptions)
        correction = (stats.correction or "").strip()
        if correction and not correction.lower().startswith("none"):
            sentences.append(f"P values were adjusted using {stats.correction}.")
        if stats.alt is not None:
            sentences.append(_pseudo_sentence(stats, r))
    return " ".join(sentences)


def results_draft(design: Design, stats: Stats) -> str:
    r = replicate_nouns(design, stats)
    sentences: list[str] = []
    if stats.dose_fit is not None:
        sentences.append(
            f"The dose–response was well described by a four-parameter logistic "
            f"model (R² = {stats.dose_fit.r2:.4f}), with {_fit_clause(stats, include_r2=False)}.")
    else:
        if not _is_number(stats.p):
            sentences.append(f"The {stats.test} was evaluated ({_stat_string(stats)}).")
        else:
            verdict = "significant" if stats.p < 0.05 else "non-significant"
            sentences.append(f"The {stats.test} showed a {verdict} effect ({_stat_string(stats)}).")
        effect = _effect_sentence(stats)
        if effect:
            sentences.append(effect)
        for c in stats.comparisons:
            adj = f" ({stats.correction})" if stats.correction else ""
            sentences.append(f"Post-hoc, {c.b} versus {c.a}: {_p_text(c.p_adj)}{adj}.")
    if stats.alt is not None:
        sentences.append(
            f"Treating {r['techs']} as independent replicates would have given "
            f"{_p_text(stats.alt.p)}; the {r['unit']}-level analysis "
            f"({_p_text(_honest_p(stats))}) is reported.")
    return " ".join(sentences)


# --------------------------------------------------------------------------- #
# captions
# --------------------------------------------------------------------------- #
def figure_caption(kind: str, design: Design, stats: Stats, index: int = 1) -> str:
    """Accept the descriptive seam keys P4 uses and the canonical ChartKind."""
    kind = canonical_kind(kind)
    r = replicate_nouns(design, stats)
    resp = unit_label(design.response, design.response_unit)

    if kind == "line" and stats.timecourse:
        tname, tunit = split_column(design.time_col or "Time")
        tunit = tunit or pretty_unit(stats.notes.get("time_unit"))
        tlabel = unit_label(tname or "Time", tunit)
        ns = plotted_n(stats, "line") or (stats.n_used,)
        if len(stats.timecourse) > 1:
            head = f"Time course of {resp} over {tlabel}."
        else:
            head = f"{resp} at {tlabel} = {_num(stats.timecourse[0].t, 'g')}."
        return (f"Figure {index}. {head} Data are mean ± SEM "
                f"({_n_phrase(design, stats, ns)}). {_stat_string(stats)}.")

    if kind == "box" and stats.groups:
        ns = plotted_n(stats, "box")
        points = (f"overlaid points are individual {r['unit']} means" if r["nested"]
                  else f"overlaid points are individual {r['units']}")
        text = (f"Figure {index}. {resp} by group. Boxes show median and IQR; whiskers "
                f"extend to 1.5×IQR; {points} ({_n_phrase(design, stats, ns)}).")
        for c in stats.comparisons:
            adj = f" ({stats.correction})" if stats.correction else ""
            text += f" {c.a} vs {c.b}: {_p_text(c.p_adj)}{adj}."
        if stats.alt is not None:
            tech = r["tech"]
            tech = tech[0].lower() + tech[1:] if tech else "technical replicate"
            text += (f" Naive {tech}-level analysis: {_p_text(stats.alt.p)}; "
                     f"{r['unit']}-level model: {_p_text(_honest_p(stats))}.")
        return text

    if kind == "heatmap" and stats.plate:
        counts = Counter(w.role for w in stats.plate)
        parts = [f"{k} sample wells" if role == "sample" else f"{k} {role}s"
                 for role, k in sorted(counts.items())]
        wells = ", ".join(parts)
        if r["nested"]:
            wells += f"; {r['n_tech']} technical {r['techs']} per {r['unit']}"
        return (f"Figure {index}. Z-scored {resp} across the plate "
                f"(n = {len(stats.plate)} wells: {wells}). Colour is the z-score "
                f"relative to the sample wells; standards and blanks are retained for QC.")

    if kind == "4pl" and stats.dose_fit is not None:
        unit = pretty_unit(stats.dose_unit)
        ns = plotted_n(stats, "4pl") or (stats.n_used,)
        return (f"Figure {index}. Dose–response of {resp} versus dose ({unit}). Points are "
                f"mean ± SEM ({_n_phrase(design, stats, ns, 'per dose level')}); the line is "
                f"a four-parameter logistic fit with a 95% CI band. {_fit_clause(stats)}.")

    return f"Figure {index}. {resp}."


def build_report(design: Design, stats: Stats, figures: list[Figure],
                 compliance: list[ComplianceCheck] | None = None) -> Report:
    captions = [f.caption for f in figures if f.caption]
    return Report(
        methods=methods_paragraph(design, stats),
        results=results_draft(design, stats),
        captions=captions,
        compliance=list(compliance or []),
        stats_notes=dict(stats.notes),
    )
