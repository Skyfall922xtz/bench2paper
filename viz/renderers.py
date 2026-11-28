"""The four journal renderers.

Every renderer:
  * takes a :class:`~viz.themes.Theme` (one code path for all journals),
  * builds a matplotlib figure,
  * returns a :class:`~contracts.Figure` whose ``spec`` is rich enough to
    re-render *and* to compliance-check without the original instrument file.

``rerender_from_spec(spec)`` reproduces a figure byte-for-byte (same pixel
buffer) from its spec alone -- the backbone of the reproducibility bundle.
"""

from __future__ import annotations

from typing import Any

import matplotlib as mpl
import numpy as np
from matplotlib.figure import Figure as MplFigure

from contracts import Design, Figure, Stats
from viz.themes import (
    Theme,
    diverging_cmap,
    get_theme,
    new_figure,
    series_colors,
    style_axes,
    theme_rcparams,
)

# --------------------------------------------------------------------------- #
# exact-p formatting (Nature house style)
# --------------------------------------------------------------------------- #
def format_p(p: float) -> str:
    """``p<0.001`` below threshold, otherwise 3 significant figures."""
    if p < 0.001:
        return "p<0.001"
    return f"p={p:.3g}"


def _pretty_unit(u: str) -> str:
    """Render ASCII unit spellings with proper symbols (uM -> µM)."""
    return {"uM": "µM", "ug": "µg", "uL": "µL"}.get(u, u)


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
    return np.stack([g_b, g_t, g_e, g_h], axis=-1)  # (..., 4)


# --------------------------------------------------------------------------- #
# significance brackets
# --------------------------------------------------------------------------- #
def add_significance_brackets(ax, pairs: list[dict], y_base: float, y_span: float,
                              theme: Theme) -> None:
    """Stacked brackets with exact-p labels. ``pairs``: {i, j, p} index pairs."""
    if not pairs:
        return
    tip = y_span * 0.015
    step = y_span * 0.10
    ordered = sorted(pairs, key=lambda d: abs(d["j"] - d["i"]))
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
def _plot_timecourse(ax, data: dict, theme: Theme) -> None:
    times = np.asarray(data["times"], dtype=float)
    colors = series_colors(theme, len(data["series"]))
    for s, c in zip(data["series"], colors):
        m = np.asarray(s["means"], dtype=float)
        e = np.asarray(s["sems"], dtype=float)
        ax.fill_between(times, m - e, m + e, color=c, alpha=0.20, linewidth=0)
        ax.plot(times, m, color=c, lw=theme.data_lw, marker="o",
                ms=theme.marker_size, label=s["label"], zorder=3)
    ax.set_xlabel(data["labels"]["x"])
    ax.set_ylabel(data["labels"]["y"])
    ax.legend(frameon=False, loc="best")
    style_axes(ax, theme)


def _plot_groups(ax, data: dict, theme: Theme) -> None:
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

    # deterministic symmetric jitter (no RNG -> identical re-render)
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
    ax.set_ylim(y_min - 0.12 * span, y_max + 0.12 * span)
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
    finite = mat[np.isfinite(mat)]
    mu, sd = float(finite.mean()), float(finite.std(ddof=0)) or 1.0
    z = (mat - mu) / sd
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
    cbar.set_label("z-score", fontsize=theme.tick_pt)
    cbar.ax.tick_params(labelsize=theme.tick_pt, width=theme.axis_lw)
    cbar.outline.set_linewidth(theme.axis_lw)


def _plot_dose(ax, data: dict, theme: Theme) -> None:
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
            f" EC50={e:.3g} {_pretty_unit(data.get('dose_unit', ''))}",
            fontsize=theme.tick_pt, va="top", ha="left")
    ax.set_xscale("log")
    ax.set_xlabel(data["labels"]["x"])
    ax.set_ylabel(data["labels"]["y"])
    ax.legend(frameon=False, loc="best")
    style_axes(ax, theme)


_PLOTTERS = {
    "timecourse": _plot_timecourse,
    "groups": _plot_groups,
    "heatmap": _plot_heatmap,
    "dose_response": _plot_dose,
}


# --------------------------------------------------------------------------- #
# spec -> figure
# --------------------------------------------------------------------------- #
def _figure_from_spec(spec: dict, caption: str) -> tuple[Figure, MplFigure]:
    theme = get_theme(spec["template"])
    # Scoped rc_context + OO figure: no pyplot, no global rcParams mutation.
    with mpl.rc_context(theme_rcparams(theme)):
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
def _base_spec(kind: str, figure_id: str, theme: Theme, span: str,
               height_mm: float, labels: dict, data: dict, **extra) -> dict:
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


def render_timecourse(stats: Stats, design: Design, theme: Theme, *,
                      figure_id: str = "fig1_timecourse", span: str = "single",
                      caption: str = "") -> tuple[Figure, MplFigure]:
    times = [tp.t for tp in stats.timecourse]
    labels = sorted({g.label for tp in stats.timecourse for g in tp.groups})
    series = []
    for lab in labels:
        means, sems = [], []
        for tp in stats.timecourse:
            g = next(g for g in tp.groups if g.label == lab)
            means.append(g.mean)
            sems.append(g.sem)
        series.append({"label": lab, "means": means, "sems": sems, "n": stats.groups[0].n if stats.groups else 0})
    xunit = design.time_unit or ""
    yunit = design.response_unit or ""
    data = {"times": times, "series": series,
            "labels": {"x": f"{design.time_factor or 'Time'} ({xunit})".strip(),
                       "y": f"{design.response} ({yunit})".strip()}}
    spec = _base_spec("timecourse", figure_id, theme, span, theme.width_mm(span) * 0.72,
                      data["labels"], data,
                      units={"x": xunit, "y": yunit},
                      n=series[0]["n"] if series else 0,
                      replicate_type=stats.notes.get("replicate_type", "biological"),
                      error="SEM")
    return _figure_from_spec(spec, caption)


def render_groups(stats: Stats, design: Design, theme: Theme, *,
                  figure_id: str = "fig2_groups", span: str = "single",
                  caption: str = "") -> tuple[Figure, MplFigure]:
    groups = [{"label": g.label, "values": list(g.values), "n": g.n,
               "mean": g.mean, "sem": g.sem} for g in stats.groups]
    idx = {g.label: i for i, g in enumerate(stats.groups)}
    sig = [{"i": idx[c.a], "j": idx[c.b], "p": c.p_adj, "a": c.a, "b": c.b}
           for c in stats.comparisons if c.a in idx and c.b in idx]
    yunit = design.response_unit or ""
    data = {"groups": groups, "significance": sig,
            "labels": {"y": f"{design.response} ({yunit})".strip()}}
    spec = _base_spec("groups", figure_id, theme, span, theme.width_mm(span) * 0.80,
                      data["labels"], data,
                      units={"x": "", "y": yunit},
                      n=groups[0]["n"] if groups else 0,
                      replicate_type=stats.notes.get("replicate_type", "biological"),
                      error="SEM", significance=sig)
    return _figure_from_spec(spec, caption)


def render_heatmap(stats: Stats, design: Design, theme: Theme, *,
                   figure_id: str = "fig3_plate", span: str = "single",
                   caption: str = "") -> tuple[Figure, MplFigure]:
    rows = "ABCDEFGH"
    ncols = max((w.col for w in stats.plate), default=12)
    wells = [{"row": w.row, "col": w.col, "value": w.value, "role": w.role}
             for w in stats.plate]
    data = {"rows": rows, "ncols": ncols, "wells": wells,
            "labels": {"x": "Well column", "y": "Well row"}}
    spec = _base_spec("heatmap", figure_id, theme, span, theme.width_mm(span) * 0.66,
                      data["labels"], data,
                      units={"x": "", "y": ""}, n=len(wells),
                      replicate_type="technical (single plate)", error="none",
                      zscore=True)
    return _figure_from_spec(spec, caption)


def render_dose(stats: Stats, design: Design, theme: Theme, *,
                figure_id: str = "fig4_dose", span: str = "single",
                caption: str = "") -> tuple[Figure, MplFigure]:
    fit = stats.dose_fit
    points = [{"dose": p.dose, "mean": p.mean, "sem": p.sem, "n": p.n}
              for p in stats.dose_points]
    unit = stats.dose_unit or "uM"
    yunit = design.response_unit or ""
    data = {"points": points, "dose_unit": unit,
            "fit": {"bottom": fit.bottom, "top": fit.top, "ec50": fit.ec50,
                    "hill": fit.hill, "cov": [list(r) for r in fit.cov],
                    "ec50_ci": list(fit.ec50_ci)},
            "labels": {"x": f"Dose ({_pretty_unit(unit)})",
                       "y": f"{design.response} ({yunit})".strip()}}
    spec = _base_spec("dose_response", figure_id, theme, span, theme.width_mm(span) * 0.72,
                      data["labels"], data,
                      units={"x": unit, "y": yunit},
                      n=points[0]["n"] if points else 0,
                      replicate_type=stats.notes.get("replicate_type", "biological"),
                      error="SEM + 95% CI")
    return _figure_from_spec(spec, caption)


RENDERERS = {
    "timecourse": render_timecourse,
    "groups": render_groups,
    "heatmap": render_heatmap,
    "dose_response": render_dose,
}