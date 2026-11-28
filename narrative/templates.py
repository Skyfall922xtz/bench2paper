"""Journal-voice narrative, generated deterministically from Design + Stats.

No LLM in this path: every sentence is a template with slots filled from the
frozen contracts.  The same inputs always yield the same prose.
"""

from __future__ import annotations

import re

from contracts import ComplianceCheck, Design, Figure, Report, Stats
from viz.renderers import format_p


def _stat_string(stats: Stats) -> str:
    """e.g. ``F(1,50) = 19.83, p<0.001`` or ``t(10) = 2.05, p=0.0672``."""
    t = stats.test.lower()
    if "anova" in t:
        sym = "F"
    elif "t-test" in t or "t test" in t:
        sym = "t"
    elif "wilcoxon" in t:
        sym = "W"
    elif "mann" in t:
        sym = "U"
    elif "logistic" in t or "4pl" in t:
        sym = "EC50"
    else:
        sym = "stat"
    # A 4PL fit is an estimation, not a hypothesis test: report EC50 + R², not a
    # meaningless p value. The engine stores statistic=F, effect_size=EC50 and
    # R² in dose_fit.r2 — read the unambiguous dose_fit fields, not statistic.
    if sym == "EC50":
        fit = stats.dose_fit
        ec50 = fit.ec50 if fit is not None else stats.effect_size
        r2 = fit.r2 if fit is not None else float("nan")
        return f"EC50 = {ec50:.3g}, R² = {r2:.4f}"
    df = ""
    if stats.df:
        df = "(" + ",".join(f"{d:g}" for d in stats.df) + ")"
    p_part = format_p(stats.p) if stats.p is not None else "p=n/a"
    return f"{sym}{df} = {stats.statistic:.3g}, {p_part}"


def _design_sentence(design: Design) -> str:
    parts = []
    for name, levels in design.factors.items():
        parts.append(f"{name} ({', '.join(map(str, levels))})")
    factors = "; ".join(parts) if parts else "the recorded factors"
    nesting = design.replication.nesting or "independent replicates"
    return f"The design comprised {factors}, with {nesting}"


def methods_paragraph(design: Design, stats: Stats) -> str:
    n = stats.n_used
    rep = stats.notes.get("replicate_type", "biological")
    err = stats.notes.get("error", "SEM")
    posthoc = ""
    if stats.notes.get("posthoc") and "anova" in stats.test.lower():
        posthoc = f" with {stats.notes['posthoc']} post-hoc"
    sentences = [
        f"Data are mean ± {err} (n = {n} {rep} replicates).",
        _design_sentence(design) + ".",
        f"Comparisons used {stats.test}{posthoc} ({_stat_string(stats)}).",
    ]
    if stats.comparisons:
        c = stats.comparisons[0]
        sentences.append(
            f"Endpoint {c.a} versus {c.b} differences were assessed with "
            f"{c.test} ({format_p(c.p_adj)})."
        )
    corr = stats.correction
    if corr and not corr.lower().startswith("none"):
        sentences.append(f"P values were adjusted using {corr}.")
    if stats.assumptions:
        outcomes = ", ".join(
            f"{k} {'satisfied' if v else 'violated'}" for k, v in stats.assumptions.items()
        )
        sentences.append(f"Assumption checks: {outcomes}.")
    if stats.alt is not None:
        honest_endpoint = stats.comparisons[0].p_adj if stats.comparisons else stats.p
        sentences.append(
            f"A naive well-level analysis gave {format_p(stats.alt.p)}; the honest "
            f"{rep}-level endpoint comparison gave {format_p(honest_endpoint)}, "
            f"avoiding pseudo-replication."
        )
    return " ".join(sentences)


def figure_caption(kind: str, design: Design, stats: Stats, index: int = 1) -> str:
    # Accept the descriptive seam keys P4 uses and the canonical ChartKind.
    kind = {"timecourse": "line", "groups": "box", "dose_response": "4pl"}.get(kind, kind)
    n = stats.n_used
    rep = stats.notes.get("replicate_type", "biological")
    resp = design.response
    unit = design.response_unit or ""
    ru = f" ({unit})" if unit else ""
    if kind == "line":
        tu = stats.notes.get("time_unit", "")
        tname = re.sub(r"\s*\[.*?\]", "", design.time_col or "time")
        return (
            f"Figure {index}. Time course of {resp}{ru} over {tname}"
            f"{f' ({tu})' if tu else ''}. Data are mean ± SEM (n = {n} {rep} replicates per "
            f"group). {_stat_string(stats)}."
        )
    if kind == "box":
        comp = ""
        if stats.comparisons:
            c = stats.comparisons[0]
            comp = f" {c.a} vs {c.b}: {format_p(c.p_adj)}."
        return (
            f"Figure {index}. {resp}{ru} by group. Boxes show median and IQR; whiskers "
            f"extend to 1.5×IQR; overlaid points are individual {rep} replicates "
            f"(n = {n} per group).{comp}"
        )
    if kind == "heatmap":
        nw = len(stats.plate)
        return (
            f"Figure {index}. Z-scored {resp} across the plate (n = {nw} wells, "
            f"technical replicates). Standards and blanks are retained for QC."
        )
    if kind == "4pl" and stats.dose_fit is not None:
        fit = stats.dose_fit
        du = stats.dose_unit or ""
        ci = fit.ec50_ci
        return (
            f"Figure {index}. Dose–response of {resp}{ru} versus dose ({du}). Points are "
            f"mean ± SEM (n = {n} {rep} replicates); the line is a four-parameter logistic "
            f"fit with a 95% CI band. EC50 = {fit.ec50:.3g} {du} "
            f"(95% CI {ci[0]:.3g}–{ci[1]:.3g}), Hill = {fit.hill:.3g}, R² = {fit.r2:.4f}."
        )
    return f"Figure {index}. {resp}{ru}."


def results_draft(design: Design, stats: Stats) -> str:
    sig = "significant" if stats.p < 0.05 else "non-significant"
    sentences = [
        f"The {stats.test} showed a {sig} effect ({_stat_string(stats)}; "
        f"{stats.effect_name} = {stats.effect_size:.3g})."
    ]
    if stats.comparisons and stats.ci is not None:
        c = stats.comparisons[0]
        lo, hi = stats.ci
        sentences.append(
            f"At the endpoint, {c.b} versus {c.a} yielded {format_p(c.p_adj)} "
            f"(mean difference 95% CI {lo:.3g} to {hi:.3g})."
        )
    if stats.dose_fit is not None:
        f = stats.dose_fit
        sentences.append(
            f"The dose–response was well described by a four-parameter logistic model "
            f"(R² = {f.r2:.4f}) with EC50 = {f.ec50:.3g} {stats.dose_unit or ''}."
        )
    if stats.alt is not None:
        sentences.append(
            "Treating technical replicates as independent (naive) would have inflated "
            f"significance ({format_p(stats.alt.p)}); the honest analysis is reported."
        )
    return " ".join(sentences)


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