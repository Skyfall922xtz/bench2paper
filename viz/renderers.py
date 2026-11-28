"""The four journal renderers (canonical ChartKind: line / box / heatmap / 4pl).

Every renderer:
  * takes a :class:`~viz.themes.Theme` (one code path for all journals),
  * builds a matplotlib figure via the thread-safe OO API,
  * returns a :class:`~contracts.Figure` whose ``spec`` is rich enough to
    re-render *and* to compliance-check without the original instrument file.
  * consumes the canonical ``Stats`` plotting payloads only -- it never
    re-derives a statistic.

``rerender_from_spec(spec)`` reproduces a figure's pixel buffer from its spec
alone -- the backbone of the reproducibility bundle.

Replicate vocabulary (shared with the narrative): ``replicate_nouns`` describes
the experimental unit from the canonical ``Design.replication``.  ``Stats.n_used``
counts *observations* (for a nested design that is subjects x technical
replicates), so it is never printed as the biological n; the per-group counts
that are actually plotted come from ``plotted_n``.
"""

from __future__ import annotations

import math
import re

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure as MplFigure
from matplotlib.ticker import FormatStrFormatter

from contracts import Design, Figure, Stats
from viz.themes import (
    RENDER_LOCK,
    Theme,
    diverging_cmap,
    get_theme,
    new_figure,
    series_colors,
    style_axes,
    theme_rcparams,
)

# Descriptive seam keys (P4's pipeline/publication.py) -> canonical ChartKind.
_KIND_ALIASES = {"timecourse": "line", "groups": "box", "dose_response": "4pl"}


def canonical_kind(kind: str) -> str:
    return _KIND_ALIASES.get(kind, kind)


# --------------------------------------------------------------------------- #
# exact-p formatting (Nature house style)
# --------------------------------------------------------------------------- #
def is_finite_number(v) -> bool:
    """A real, finite number (bools and None are not statistics)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def format_p(p) -> str:
    """``p<0.001`` below threshold, otherwise 3 significant figures.

    The canonical contract allows ``p=None``; that is reported, never crashed on.
    """
    if not is_finite_number(p):
        return "p not reported"
    if p < 0.001:
        return "p<0.001"
    return f"p={p:.3g}"


# --------------------------------------------------------------------------- #
# units and replicate vocabulary
# --------------------------------------------------------------------------- #
# Unit strings that carry no physical dimension are never printed as a unit.
_DIMENSIONLESS = {
    "", "dimensionless", "1", "none", "null", "nan", "au", "a.u.", "a.u",
    "arb", "arb.", "arbitrary", "arbitrary units",
}

_IRREGULAR_PLURALS = {"mouse": "mice", "person": "people", "child": "children"}


def pretty_unit(u: str | None) -> str:
    u = (u or "").strip()
    if u.lower() in _DIMENSIONLESS:
        return ""
    return {"uM": "µM", "ug": "µg", "uL": "µL"}.get(u, u)


def unit_label(name: str, unit: str | None) -> str:
    """``("Time", "h") -> "Time (h)"``; dimensionless units are omitted."""
    u = pretty_unit(unit)
    return f"{name} ({u})" if u else name


def split_column(col: str | None) -> tuple[str, str]:
    """``"Time [h]" -> ("Time", "h")``; a bare name yields no unit."""
    m = re.match(r"^(.*?)\s*\[([^\]]+)\]\s*$", col or "")
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return (col or "").strip(), ""


def _plural(word: str) -> str:
    w = (word or "").strip().lower()
    if not w:
        return "replicates"
    if w in _IRREGULAR_PLURALS:
        return _IRREGULAR_PLURALS[w]
    if w.endswith(("s", "x", "ch", "sh")):
        return w + "es"
    if w.endswith("y") and w[-2:-1] not in "aeiou":
        return w[:-1] + "ies"
    return w + "s"


def replicate_nouns(design: Design, stats: Stats | None = None) -> dict:
    """Describe the experimental unit from the canonical ``Design.replication``.

    The replicate level is read from the design (falling back to P2's notes);
    it is never assumed to be "biological".  ``nested`` is True when technical
    replicates sit inside the unit, in which case ``unit`` is the subject and
    ``tech`` the technical replicate (e.g. wells within mice).
    """
    rep = design.replication
    notes = stats.notes if stats is not None else {}
    unit = notes.get("unit") or rep.subject_col or "replicate"
    tech = rep.technical_col or "technical replicate"
    level = rep.level if rep.level in ("biological", "technical") else ""
    if not level and notes.get("replicate") in ("biological", "technical"):
        level = notes["replicate"]
    n_tech = int(rep.n_tech or 0)
    return {
        "unit": unit,
        "units": _plural(unit),
        "tech": tech,
        "techs": _plural(tech),
        "n_tech": n_tech,
        "nested": n_tech > 1,
        "level": level,
        "n_bio": int(rep.n_bio or 0),
    }


def plotted_n(stats: Stats, kind: str) -> tuple[int, ...]:
    """Distinct per-group replicate counts the renderer actually plots."""
    kind = canonical_kind(kind)
    if kind == "line":
        ns = [g.n for tp in stats.timecourse for g in tp.groups]
    elif kind == "box":
        ns = [g.n for g in stats.groups]
    elif kind == "4pl":
        ns = [p.n for p in stats.dose_points]
    elif kind == "heatmap":
        ns = [len(stats.plate)] if stats.plate else []
    else:
        ns = []
    return tuple(sorted(set(ns)))


def n_text(ns) -> str:
    """``[3] -> "3"``; unequal group sizes are reported as a range ``"3–8"``."""
    ns = sorted(set(ns))
    if not ns:
        return "0"
    return str(ns[0]) if ns[0] == ns[-1] else f"{ns[0]}–{ns[-1]}"


def _fourpl(x, bottom, top, ec50, hill):
    x = np.asarray(x, dtype=float)
    return bottom + (top - bottom) / (1.0 + (ec50 / x) ** hill)


def _fourpl_grad(x, bottom, top, ec50, hill):
    """Gradient of the 4PL wrt (bottom, top, ec50, hill) for the delta method."""
    x = np.asarray(x, dtype=float)
    u = (ec50 / x) ** hill
    den = 1.0 + u
    g_b = u / den
    g_t = 1.0 / den
    g_e = -(top - bottom) * hill * u / (ec50 * den ** 2)
    g_h = -(top - bottom) * u * np.log(ec50 / x) / den ** 2
    return np.stack([g_b, g_t, g_e, g_h], axis=-1)


# --------------------------------------------------------------------------- #
# significance brackets
# --------------------------------------------------------------------------- #
def add_significance_brackets(ax, pairs: list[dict], y_base: float, y_span: float,
                              theme: Theme) -> None:
    if not pairs:
        return
    tip = y_span * 0.015
    step = y_span * 0.10
    # A comparison without a usable p value gets no bracket.
    ordered = sorted((pr for pr in pairs if is_finite_number(pr.get("p"))),
                     key=lambda d: abs(d["j"] - d["i"]))
    top = y_base
    for level, pr in enumerate(ordered):
        y = y_base + (level + 1) * step
        xi, xj = pr["i"], pr["j"]
        ax.plot([xi, xi, xj, xj], [y - tip, y, y, y - tip],
                lw=theme.error_lw, color="black", clip_on=False)
        ax.text((xi + xj) / 2.0, y + tip * 0.4, format_p(pr["p"]),
                ha="center", va="bottom", fontsize=theme.tick_pt, color="black")
        top = y + tip
    ax.set_ylim(top=top + step * 0.6)


# --------------------------------------------------------------------------- #
# plot cores (shared by public renderers and rerender_from_spec)
# --------------------------------------------------------------------------- #
def _plot_line(ax, data: dict, theme: Theme) -> None:
    times = np.asarray(data["times"], dtype=float)
    colors = series_colors(theme, len(data["series"]))
    # A single time point cannot form a course: draw each group as a point with
    # a SEM error bar instead of a one-point "line".
    single = times.size == 1
    for s, c in zip(data["series"], colors):
        m = np.asarray(s["means"], dtype=float)
        e = np.asarray(s["sems"], dtype=float)
        if single:
            ax.errorbar(times, m, yerr=e, fmt="o", color=c, ms=theme.marker_size,
                        elinewidth=theme.error_lw, capsize=2, capthick=theme.error_lw,
                        label=s["label"], zorder=3)
        else:
            ax.fill_between(times, m - e, m + e, color=c, alpha=0.20, linewidth=0)
            ax.plot(times, m, color=c, lw=theme.data_lw, marker="o",
                    ms=theme.marker_size, label=s["label"], zorder=3)
    ax.set_xlabel(data["labels"]["x"])
    ax.set_ylabel(data["labels"]["y"])
    ax.legend(frameon=False, loc="best")
    if single:
        t = float(times[0])
        pad = abs(t) * 0.25 or 1.0
        ax.set_xlim(t - pad, t + pad)
        ax.set_xticks([t])
        ax.xaxis.set_major_formatter(FormatStrFormatter("%g"))
    style_axes(ax, theme)


def _plot_box(ax, data: dict, theme: Theme) -> None:
    groups = data["groups"]
    k = len(groups)
    pos = np.arange(k)
    colors = series_colors(theme, k)
    values = [np.asarray(g["values"], dtype=float) for g in groups]

    bp = ax.boxplot(
        values, positions=pos, widths=0.5, patch_artist=True, showfliers=False,
        medianprops=dict(color="black", lw=theme.data_lw),
        whiskerprops=dict(lw=theme.error_lw), capprops=dict(lw=theme.error_lw),
        boxprops=dict(lw=theme.error_lw),
    )
    for patch, c in zip(bp["boxes"], colors):
        patch.set_facecolor(c)
        patch.set_alpha(0.30)
        patch.set_edgecolor(c)

    # Deterministic symmetric jitter (no RNG -> identical re-render).
    for i, (vals, c) in enumerate(zip(values, colors)):
        n = len(vals)
        jitter = np.linspace(-0.13, 0.13, n) if n > 1 else np.zeros(1)
        ax.scatter(pos[i] + jitter, vals, s=theme.marker_size ** 2, color=c,
                   edgecolor="white", linewidth=0.3, zorder=4)

    ax.set_xticks(pos)
    ax.set_xticklabels([g["label"] for g in groups])
    ax.set_ylabel(data["labels"]["y"])
    ax.set_xlim(-0.5, k - 0.5)

    all_vals = np.concatenate(values)
    y_min, y_max = float(all_vals.min()), float(all_vals.max())
    span = (y_max - y_min) or 1.0
    # Reserve room for the pseudo-replication note so it never overlaps data.
    pseudo = data.get("pseudo")
    bottom_pad = 0.24 if pseudo else 0.12
    ax.set_ylim(y_min - bottom_pad * span, y_max + 0.12 * span)

    # Make pseudo-replication legible: naive (technical) vs honest (unit) level.
    if pseudo:
        ax.text(0.02, 0.02,
                f"naive {pseudo['naive']} ({pseudo['naive_unit']}) vs "
                f"honest {pseudo['honest']} ({pseudo['honest_unit']})",
                transform=ax.transAxes, va="bottom", ha="left",
                fontsize=theme.tick_pt, color="black")

    sig = [{"i": p["i"], "j": p["j"], "p": p["p"]} for p in data.get("significance", [])]
    add_significance_brackets(ax, sig, y_max + 0.06 * span, span, theme)
    style_axes(ax, theme)


def _plot_heatmap(ax, data: dict, theme: Theme) -> None:
    rows = data["rows"]
    ncols = data["ncols"]
    mat = np.full((len(rows), ncols), np.nan)
    ridx = {r: i for i, r in enumerate(rows)}
    for w in data["wells"]:
        mat[ridx[w["row"]], w["col"] - 1] = w["value"]
    values = np.array([w["value"] for w in data["wells"]], dtype=float)
    roles = np.array([w.get("role", "sample") for w in data["wells"]])
    # Reference the colour scale on SAMPLE wells: standards and blanks span a far
    # wider range and would wash out the sample structure. Controls are still
    # drawn (saturating at +/-3) as plate landmarks.
    ref = values[roles == "sample"] if data.get("zref", "sample") == "sample" else values
    if ref.size < 2:
        ref = values
    sd = float(ref.std(ddof=0))
    mu = float(ref.mean())
    z = (mat - mu) / (sd if sd > 0 else 1.0)
    im = ax.imshow(z, cmap=diverging_cmap(), vmin=-3, vmax=3, aspect="auto",
                   interpolation="nearest")
    ax.set_xticks(np.arange(ncols))
    ax.set_xticklabels([str(c) for c in range(1, ncols + 1)])
    ax.set_yticks(np.arange(len(rows)))
    ax.set_yticklabels(list(rows))
    ax.set_xlabel(data["labels"]["x"])
    ax.set_ylabel(data["labels"]["y"])
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(width=0, labelsize=theme.tick_pt)
    cbar = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
    cbar.set_label("z-score (sample wells)" if ref is not values else "z-score",
                   fontsize=theme.tick_pt)
    cbar.ax.tick_params(labelsize=theme.tick_pt, width=theme.axis_lw)
    cbar.outline.set_linewidth(theme.axis_lw)


def _plot_4pl(ax, data: dict, theme: Theme) -> None:
    pts = data["points"]
    doses = np.asarray([p["dose"] for p in pts], dtype=float)
    means = np.asarray([p["mean"] for p in pts], dtype=float)
    sems = np.asarray([p["sem"] for p in pts], dtype=float)
    colors = series_colors(theme, 2)
    ax.errorbar(doses, means, yerr=sems, fmt="o", color=colors[0],
                ms=theme.marker_size, lw=theme.error_lw, capsize=2,
                capthick=theme.error_lw, label="mean ± SEM", zorder=3)

    fit = data["fit"]
    b, t, e, h = fit["bottom"], fit["top"], fit["ec50"], fit["hill"]
    grid = np.logspace(np.log10(doses.min()), np.log10(doses.max()), 240)
    ax.plot(grid, _fourpl(grid, b, t, e, h), color=colors[1], lw=theme.data_lw,
            label="4PL fit", zorder=2)

    cov = np.asarray(fit.get("cov") or [], dtype=float)
    if cov.size == 16:
        grad = _fourpl_grad(grid, b, t, e, h)
        var = np.einsum("...i,ij,...j->...", grad, cov, grad)
        se = np.sqrt(np.clip(var, 0, None))
        yhat = _fourpl(grid, b, t, e, h)
        ax.fill_between(grid, yhat - 1.96 * se, yhat + 1.96 * se,
                        color=colors[1], alpha=0.18, linewidth=0, label="95% CI")

    ax.axvline(e, color="black", lw=theme.error_lw, ls="--", zorder=1)
    ymin, ymax = ax.get_ylim()
    ax.text(e, ymax - 0.03 * (ymax - ymin),
            f" EC50={e:.3g} {pretty_unit(data.get('dose_unit', ''))}",
            fontsize=theme.tick_pt, va="top", ha="left")
    ax.set_xscale("log")
    ax.set_xlabel(data["labels"]["x"])
    ax.set_ylabel(data["labels"]["y"])
    ax.legend(frameon=False, loc="best")
    style_axes(ax, theme)


_PLOTTERS = {"line": _plot_line, "box": _plot_box, "heatmap": _plot_heatmap, "4pl": _plot_4pl}


# --------------------------------------------------------------------------- #
# spec -> figure
# --------------------------------------------------------------------------- #
def _figure_from_spec(spec: dict, caption: str) -> tuple[Figure, MplFigure]:
    theme = get_theme(spec["template"])
    with RENDER_LOCK, mpl.rc_context(theme_rcparams(theme)):
        fig, ax = new_figure(theme, span=spec.get("span", "single"),
                             height_mm=spec.get("height_mm"))
        _PLOTTERS[spec["kind"]](ax, spec["data"], theme)
        fig.subplots_adjust(left=0.16, right=0.94, top=0.92, bottom=0.16)
    w_mm = float(fig.get_size_inches()[0] * 25.4)
    h_mm = float(fig.get_size_inches()[1] * 25.4)
    figure = Figure(
        id=spec["id"], kind=spec["kind"], template=spec["template"],
        width_mm=w_mm, height_mm=h_mm, dpi=theme.dpi, caption=caption, spec=spec,
    )
    return figure, fig


def rerender_from_spec(spec: dict) -> tuple[Figure, MplFigure]:
    """Reproduce a figure from its spec alone (used by reproduce.py)."""
    return _figure_from_spec(spec, spec.get("caption", ""))


# --------------------------------------------------------------------------- #
# public renderers: Stats + Design -> Figure
# --------------------------------------------------------------------------- #
def _base_spec(kind, figure_id, theme, span, height_mm, labels, data, **extra) -> dict:
    spec = {
        "id": figure_id, "kind": kind, "template": theme.name, "span": span,
        "height_mm": height_mm, "dpi": theme.dpi, "data": data, "labels": labels,
        "palette": list(theme.palette),
        "fonts": {"base": theme.base_pt, "tick": theme.tick_pt,
                  "label": theme.label_pt, "min": theme.min_font_pt},
        "lines": {"axis": theme.axis_lw, "data": theme.data_lw, "error": theme.error_lw},
        "spines": {"top": theme.top_spine, "right": theme.right_spine},
        "grid": theme.grid,
    }
    spec.update(extra)
    return spec


def _replicate_fields(stats: Stats, design: Design, kind: str) -> dict:
    """Per-group replicate counts + replicate type, straight from the payloads."""
    ns = plotted_n(stats, kind)
    nouns = replicate_nouns(design, stats)
    return {
        "n": ns[0] if ns else 0,           # plotted n per group (never n_used)
        "replicate_n": list(ns),
        "n_observations": stats.n_used,    # observations the test actually used
        "replicate_type": nouns["level"] or stats.notes.get("replicate", ""),
    }


def render_timecourse(stats: Stats, design: Design, theme: Theme, *,
                      figure_id: str = "fig1_line", span: str = "single",
                      caption: str = "") -> tuple[Figure, MplFigure]:
    times = [tp.t for tp in stats.timecourse]
    labels = sorted({g.label for tp in stats.timecourse for g in tp.groups})
    series = []
    for lab in labels:
        means, sems, ns = [], [], []
        for tp in stats.timecourse:
            g = next(g for g in tp.groups if g.label == lab)
            means.append(g.mean)
            sems.append(g.sem)
            ns.append(g.n)
        series.append({"label": lab, "means": means, "sems": sems,
                       "n": min(ns) if ns else 0})
    tname, tunit = split_column(design.time_col or "Time")
    tunit = tunit or pretty_unit(stats.notes.get("time_unit"))
    yunit = pretty_unit(design.response_unit)
    data = {"times": times, "series": series,
            "labels": {"x": unit_label(tname or "Time", tunit),
                       "y": unit_label(design.response, yunit)}}
    spec = _base_spec("line", figure_id, theme, span, theme.width_mm(span) * 0.72,
                      data["labels"], data,
                      units={"x": tunit, "y": yunit}, error="SEM",
                      **_replicate_fields(stats, design, "line"))
    return _figure_from_spec(spec, caption)


def render_groups(stats: Stats, design: Design, theme: Theme, *,
                  figure_id: str = "fig2_box", span: str = "single",
                  caption: str = "") -> tuple[Figure, MplFigure]:
    groups = [{"label": g.label, "values": list(g.values), "n": g.n,
               "mean": g.mean, "sem": g.sem} for g in stats.groups]
    idx = {g.label: i for i, g in enumerate(stats.groups)}
    sig = [{"i": idx[c.a], "j": idx[c.b], "p": c.p_adj, "a": c.a, "b": c.b}
           for c in stats.comparisons
           if c.a in idx and c.b in idx and is_finite_number(c.p_adj)]
    yunit = pretty_unit(design.response_unit)
    data = {"groups": groups, "significance": sig,
            "labels": {"y": unit_label(design.response, yunit)}}
    # Pseudo-replication note: shown whenever P2 supplies a naive alternative
    # (canonical mixed results carry ``alt`` with no pairwise comparisons).
    if stats.alt is not None and is_finite_number(stats.alt.p):
        nouns = replicate_nouns(design, stats)
        honest = stats.p
        if sig and is_finite_number(sig[0]["p"]):
            honest = sig[0]["p"]
        data["pseudo"] = {"naive": format_p(stats.alt.p), "naive_unit": nouns["techs"],
                          "honest": format_p(honest), "honest_unit": nouns["units"]}
    spec = _base_spec("box", figure_id, theme, span, theme.width_mm(span) * 0.80,
                      data["labels"], data,
                      units={"x": "", "y": yunit}, error="SEM", significance=sig,
                      **_replicate_fields(stats, design, "box"))
    return _figure_from_spec(spec, caption)


def render_heatmap(stats: Stats, design: Design, theme: Theme, *,
                   figure_id: str = "fig3_heatmap", span: str = "single",
                   caption: str = "") -> tuple[Figure, MplFigure]:
    # Rows follow the wells that exist on this plate (no empty A-H scaffold).
    present = sorted({w.row for w in stats.plate})
    rows = [chr(c) for c in range(ord(present[0]), ord(present[-1]) + 1)] if present else []
    ncols = max((w.col for w in stats.plate), default=0)
    wells = [{"row": w.row, "col": w.col, "value": w.value, "role": w.role}
             for w in stats.plate]
    data = {"rows": rows, "ncols": ncols, "wells": wells, "zref": "sample",
            "labels": {"x": "Well column", "y": "Well row"}}
    spec = _base_spec("heatmap", figure_id, theme, span, theme.width_mm(span) * 0.66,
                      data["labels"], data,
                      units={"x": "", "y": ""}, error="none", zscore=True,
                      **_replicate_fields(stats, design, "heatmap"))
    return _figure_from_spec(spec, caption)


def render_dose(stats: Stats, design: Design, theme: Theme, *,
                figure_id: str = "fig4_4pl", span: str = "single",
                caption: str = "") -> tuple[Figure, MplFigure]:
    fit = stats.dose_fit
    points = [{"dose": p.dose, "mean": p.mean, "sem": p.sem, "n": p.n}
              for p in stats.dose_points]
    unit = pretty_unit(stats.dose_unit) or "uM"
    yunit = pretty_unit(design.response_unit)
    data = {"points": points, "dose_unit": unit,
            "fit": {"bottom": fit.bottom, "top": fit.top, "ec50": fit.ec50,
                    "hill": fit.hill,
                    # Normalize cov to a 4x4 float matrix regardless of whether it
                    # arrived as nested tuples or lists (contracts JSON round-trip
                    # loosens inner tuples to lists); the delta-method band must be
                    # identical either way.
                    "cov": [[float(v) for v in r] for r in fit.cov],
                    "ec50_ci": list(fit.ec50_ci)},
            "labels": {"x": unit_label("Dose", unit),
                       "y": unit_label(design.response, yunit)}}
    spec = _base_spec("4pl", figure_id, theme, span, theme.width_mm(span) * 0.72,
                      data["labels"], data,
                      units={"x": unit, "y": yunit}, error="SEM + 95% CI",
                      **_replicate_fields(stats, design, "4pl"))
    return _figure_from_spec(spec, caption)


# Public seam keys are the descriptive names P4's pipeline/publication.py calls
# (timecourse/groups/heatmap/dose_response); canonical ChartKind aliases are also
# accepted. Figure.kind / spec["kind"] always carry the canonical ChartKind.
RENDERERS = {
    "timecourse": render_timecourse,
    "groups": render_groups,
    "heatmap": render_heatmap,
    "dose_response": render_dose,
    "line": render_timecourse,
    "box": render_groups,
    "4pl": render_dose,
}
