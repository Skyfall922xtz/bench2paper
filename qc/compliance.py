"""Journal compliance checker.

Inspects matplotlib *artists*, never pixels.  Emits
``list[tuple[rule, passed, detail]]`` covering:

  * minimum font size (pt)
  * axis units present
  * error bars present AND defined in the caption
  * n and replicate type stated in the caption
  * figure width (mm) and DPI
  * chartjunk rules (no top/right spines, no grid)
  * colorblind simulation (Machado et al. 2009 matrices on linear RGB)

P2 owns ``qc/metrics.py``; this module is P3's ``qc/compliance.py``.
"""

from __future__ import annotations

import itertools
import re

import numpy as np
from matplotlib.collections import PolyCollection
from matplotlib.container import ErrorbarContainer
from matplotlib.figure import Figure as MplFigure
from matplotlib.patches import Patch
from matplotlib.text import Text

from contracts import Figure
from viz.themes import Theme

# Machado, Oliveira & Fernandes (2009) dichromacy matrices, severity 1.0,
# applied in *linear* RGB.
MACHADO = {
    "protanopia": np.array([
        [0.152286, 1.052583, -0.204868],
        [0.114503, 0.786281, 0.099216],
        [-0.003882, -0.048116, 1.051998],
    ]),
    "deuteranopia": np.array([
        [0.367322, 0.860646, -0.227968],
        [0.280085, 0.672501, 0.047413],
        [-0.011820, 0.042940, 0.968881],
    ]),
    "tritanopia": np.array([
        [1.255528, -0.076749, -0.178779],
        [-0.078411, 0.930809, 0.147602],
        [0.004733, 0.691367, 0.303900],
    ]),
}

_CVD_MIN_DISTANCE = 0.10  # min pairwise sRGB distance after simulation
_ERROR_TOKENS = ("sem", "ci", "iqr", "whisker", "sd", "confidence", "error")
_NEEDS_ERROR = {"timecourse", "groups", "dose_response"}


# --------------------------------------------------------------------------- #
# color science helpers
# --------------------------------------------------------------------------- #
def _hex_to_rgb01(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _linear_to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)


def simulate_cvd(colors: list[str], kind: str) -> list[tuple[str, float, tuple[str, str]]]:
    """Return (cvd_name, min_pairwise_distance, closest_pair) per deficiency."""
    rgb = np.array([_hex_to_rgb01(c) for c in colors])
    lin = _srgb_to_linear(rgb)
    out = []
    for name, mat in MACHADO.items():
        sim = _linear_to_srgb(lin @ mat.T)
        if len(sim) < 2:
            out.append((name, 1.0, ("", "")))
            continue
        best, pair = 1.0, ("", "")
        for i, j in itertools.combinations(range(len(sim)), 2):
            d = float(np.linalg.norm(sim[i] - sim[j]))
            if d < best:
                best, pair = d, (colors[i], colors[j])
        out.append((name, best, pair))
    return out


# --------------------------------------------------------------------------- #
# artist inspection helpers
# --------------------------------------------------------------------------- #
def _all_text(fig: MplFigure) -> list[Text]:
    return [t for t in fig.findobj(match=Text) if t.get_text().strip()]


def _error_present(fig: MplFigure, kind: str) -> bool:
    if kind not in _NEEDS_ERROR:
        return True
    for ax in fig.axes:
        if kind == "timecourse" and any(isinstance(c, PolyCollection) for c in ax.collections):
            return True
        if kind == "dose_response" and (
            any(isinstance(c, ErrorbarContainer) for c in ax.containers)
            or any(isinstance(c, PolyCollection) for c in ax.collections)
        ):
            return True
        if kind == "groups" and any(isinstance(p, Patch) for p in ax.patches) and ax.lines:
            return True
    return False


def _series_colors(fig: MplFigure, figure: Figure) -> list[str]:
    """Categorical colors actually used for data series (for CVD simulation)."""
    k = {"timecourse": len(figure.spec["data"].get("series", [])),
         "groups": len(figure.spec["data"].get("groups", [])),
         "dose_response": 2}.get(figure.kind, 0)
    if k:
        return list(figure.spec.get("palette", []))[:k]
    return []


# --------------------------------------------------------------------------- #
# main entry point
# --------------------------------------------------------------------------- #
def check_figure(fig: MplFigure, figure: Figure, theme: Theme) -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    spec = figure.spec
    caption = figure.caption or ""
    cap_low = caption.lower()

    # 1. minimum font size
    texts = _all_text(fig)
    sizes = [float(t.get_fontsize()) for t in texts]
    min_pt = min(sizes) if sizes else theme.base_pt
    results.append((
        "min_font_pt", min_pt >= theme.min_font_pt - 1e-6,
        f"smallest text {min_pt:.2f}pt (limit {theme.min_font_pt:.1f}pt)",
    ))

    # 2. axis units present (where the design declares a unit)
    units = spec.get("units", {})
    ax = fig.axes[0]
    unit_ok, unit_detail = True, []
    for axis, label_txt in (("x", ax.get_xlabel()), ("y", ax.get_ylabel())):
        u = units.get(axis)
        if u:
            present = (u in label_txt) or ("(" in label_txt and ")" in label_txt)
            unit_ok &= present
            unit_detail.append(f"{axis}:'{label_txt}' unit={u}")
        elif figure.kind != "heatmap" and axis == "y":
            unit_ok &= bool(label_txt.strip())
            unit_detail.append(f"{axis}:'{label_txt}'")
    results.append(("axis_units", bool(unit_ok), "; ".join(unit_detail) or "no units required"))

    # 3. error bars present and defined in caption
    if figure.kind in _NEEDS_ERROR:
        present = _error_present(fig, figure.kind)
        defined = any(tok in cap_low for tok in _ERROR_TOKENS)
        results.append((
            "error_bars", present and defined,
            f"artists_present={present}, caption_defines_error={defined}",
        ))
    else:
        results.append(("error_bars", True, "n/a (heatmap shows z-scores)"))

    # 4. n and replicate type stated
    n_ok = bool(re.search(r"n\s*=\s*\d+", cap_low))
    rep_ok = any(w in cap_low for w in ("biological", "technical", "replicate"))
    results.append((
        "n_and_replicate", n_ok and rep_ok,
        f"n_stated={n_ok}, replicate_type_stated={rep_ok}",
    ))

    # 5. figure width in mm
    target = theme.width_mm(spec.get("span", "single"))
    actual = float(fig.get_size_inches()[0] * 25.4)
    results.append((
        "width_mm", abs(actual - target) <= 0.5,
        f"{actual:.1f}mm (target {target:.1f}mm)",
    ))

    # 6. DPI (raster exports must be >= 600)
    results.append(("dpi", fig.dpi >= 600, f"{fig.dpi:.0f} dpi (limit 600)"))

    # 7. chartjunk: no top/right spines, no grid
    junk_ok, junk_detail = True, []
    for a in fig.axes:
        for side in ("top", "right"):
            vis = a.spines[side].get_visible()
            if vis:
                junk_ok = False
                junk_detail.append(f"{side} spine visible")
        grid_on = any(t.gridline.get_visible() for t in a.xaxis.majorTicks)
        if grid_on:
            junk_ok = False
            junk_detail.append("grid on")
    results.append(("chartjunk", junk_ok, "; ".join(junk_detail) or "clean (no spines/grid)"))

    # 8. colorblind simulation
    colors = _series_colors(fig, figure)
    if len(colors) >= 2:
        for name, dist, pair in simulate_cvd(colors, figure.kind):
            results.append((
                f"colorblind_{name}", dist >= _CVD_MIN_DISTANCE,
                f"min pairwise distance {dist:.3f} (limit {_CVD_MIN_DISTANCE}), closest {pair}",
            ))
    else:
        results.append(("colorblind", True, "single series; no categorical confusion"))

    return results


def all_passed(results: list[tuple[str, bool, str]]) -> bool:
    return all(passed for _, passed, _ in results)


def to_jsonable(results: list[tuple[str, bool, str]]) -> list[dict]:
    return [{"rule": r, "passed": bool(p), "detail": d} for r, p, d in results]