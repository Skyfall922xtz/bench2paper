"""Journal compliance checker (P3 ``qc/compliance.py``).

Inspects matplotlib *artists*, never pixels.  Emits canonical
``ComplianceCheck(rule, passed, detail)`` objects covering:

  * minimum font size (pt)
  * axis units present
  * error bars present AND defined in the caption
  * n and replicate type stated in the caption
  * figure width (mm) and DPI
  * chartjunk rules (no top/right spines, no grid)
  * colorblind simulation (Machado et al. 2009 matrices on linear RGB)

P2 owns ``qc/metrics.py``; this module is P3's.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import numpy as np
from matplotlib.collections import PolyCollection
from matplotlib.container import ErrorbarContainer
from matplotlib.figure import Figure as MplFigure
from matplotlib.patches import Patch
from matplotlib.text import Text
from PIL import Image

from contracts import Figure
from viz.export import export_geometry
from viz.themes import MM_PER_INCH, Theme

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

_CVD_MIN_DISTANCE = 0.10
# An error bar must be *defined*, not merely echoed by a substring ("ci" also
# matches "circadian", "sem" matches "assembly").  Point plots must state an
# dispersion term; box plots must state how the box/whiskers are built.
_POINT_ERROR = re.compile(
    r"±\s*(?:sem|s\.?e\.?m\.?|sd|s\.?d\.?|std\.?\s*dev\.?|95\s*%\s*ci|95\s*%\s*confidence)"
    r"|95\s*%\s*(?:confidence\s+interval|ci)"
    r"|standard\s+(?:error|deviation)"
    r"|error\s+bars?"
)
_BOX_ERROR = re.compile(r"interquartile\s+range|\biqr\b|whiskers?|\bboxes\b|\bboxplots?\b")
_NEEDS_ERROR = {"line", "box", "4pl"}


def error_defined(caption_lower: str, kind: str) -> bool:
    """Whether the caption defines the dispersion the figure draws."""
    pattern = _BOX_ERROR if kind == "box" else _POINT_ERROR
    return bool(pattern.search(caption_lower))


def declares_unit(label: str, unit: str) -> bool:
    """True only when the unit is stated inside the label's parentheses
    ("Abs 450 (AU)").  Other parenthesised text is not a unit."""
    m = re.search(r"\(([^()]*)\)\s*$", label.strip())
    return bool(m) and unit.strip().lower() in m.group(1).lower()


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


def simulate_cvd(colors: list[str]) -> list[tuple[str, float, tuple[str, str]]]:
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
        if kind == "line" and (
            any(isinstance(c, PolyCollection) for c in ax.collections)  # SEM band
            or any(isinstance(c, ErrorbarContainer) for c in ax.containers)  # single time point
        ):
            return True
        if kind == "4pl" and (
            any(isinstance(c, ErrorbarContainer) for c in ax.containers)
            or any(isinstance(c, PolyCollection) for c in ax.collections)
        ):
            return True
        if kind == "box" and any(isinstance(p, Patch) for p in ax.patches) and ax.lines:
            return True
    return False


def _series_colors(fig: MplFigure, figure: Figure) -> list[str]:
    k = {"line": len(figure.spec["data"].get("series", [])),
         "box": len(figure.spec["data"].get("groups", [])),
         "4pl": 2}.get(figure.kind, 0)
    if k:
        return list(figure.spec.get("palette", []))[:k]
    return []


# "n = 3" / "n = 3–8"; the look-behind stops words like "concentration = 5".
_N_RE = re.compile(r"(?<![a-z])n\s*=\s*(\d+)(?:\s*[–-]\s*(\d+))?")
_RANGE_WORDS = ("biological", "technical", "replicate")


def _plotted_n(spec: dict) -> tuple[int, int] | None:
    """(min, max) per-group replicate counts recorded in the figure spec."""
    ns = spec.get("replicate_n")
    if not ns:
        data = spec.get("data", {})
        key = {"box": "groups", "line": "series", "4pl": "points"}.get(spec.get("kind"))
        if spec.get("kind") == "heatmap":
            ns = [len(data.get("wells", []))]
        elif key:
            ns = [item["n"] for item in data.get(key, []) if isinstance(item.get("n"), int)]
    if not ns:
        return None
    return int(min(ns)), int(max(ns))


def _range_text(lo: int, hi: int) -> str:
    return str(lo) if lo == hi else f"{lo}–{hi}"


# --------------------------------------------------------------------------- #
# main entry point
# --------------------------------------------------------------------------- #
def check_figure(fig: MplFigure, figure: Figure, theme: Theme) -> list[tuple[str, bool, str]]:
    """Emit ``list[tuple[rule, passed, detail]]`` (the seam P4's runner consumes;
    consumers wrap these into canonical ``ComplianceCheck`` for storage)."""
    results: list[tuple[str, bool, str]] = []
    spec = figure.spec
    cap_low = (figure.caption or "").lower()

    def add(rule: str, passed: bool, detail: str):
        results.append((rule, bool(passed), detail))

    # 1. minimum font size
    sizes = [float(t.get_fontsize()) for t in _all_text(fig)]
    min_pt = min(sizes) if sizes else theme.base_pt
    add("min_font_pt", min_pt >= theme.min_font_pt - 1e-6,
        f"smallest text {min_pt:.2f}pt (limit {theme.min_font_pt:.1f}pt)")

    # 2. axis units present: the declared unit must sit inside the label's parentheses
    units = spec.get("units", {})
    ax = fig.axes[0]
    unit_ok, unit_detail = True, []
    for axis, label_txt in (("x", ax.get_xlabel()), ("y", ax.get_ylabel())):
        u = (units.get(axis) or "").strip()
        if u:
            present = declares_unit(label_txt, u)
            unit_ok &= present
            unit_detail.append(f"{axis}:'{label_txt}' unit={u}")
        elif figure.kind != "heatmap" and axis == "y":
            unit_ok &= bool(label_txt.strip())
            unit_detail.append(f"{axis}:'{label_txt}'")
    add("axis_units", unit_ok, "; ".join(unit_detail) or "no units required")

    # 3. error bars present and defined in the caption
    if figure.kind in _NEEDS_ERROR:
        present = _error_present(fig, figure.kind)
        defined = error_defined(cap_low, figure.kind)
        add("error_bars", present and defined,
            f"artists_present={present}, caption_defines_error={defined}")
    else:
        add("error_bars", True, "n/a (heatmap shows z-scores)")

    # 4. n and replicate type stated
    n_match = _N_RE.search(cap_low)
    n_ok = n_match is not None
    rep_ok = (any(w in cap_low for w in _RANGE_WORDS)
              or (figure.kind == "heatmap" and "well" in cap_low))
    add("n_and_replicate", n_ok and rep_ok,
        f"n_stated={n_ok}, replicate_type_stated={rep_ok}")

    # 4b. the stated n must be the n that is actually plotted (``Stats.n_used``
    # counts observations; printing it as the replicate n is the pseudo-replication
    # lie this product exists to prevent).
    plotted = _plotted_n(spec)
    if plotted is None:
        add("caption_n_matches_payload", True, "no plotted replicate count in spec")
    elif n_match is None:
        add("caption_n_matches_payload", False, "caption states no n")
    else:
        lo = int(n_match.group(1))
        hi = int(n_match.group(2) or n_match.group(1))
        add("caption_n_matches_payload", (lo, hi) == plotted,
            f"caption n = {_range_text(lo, hi)}; plotted n = {_range_text(*plotted)}")

    # 5. width of the artifact that is actually exported (post-crop).  The
    # uncropped canvas is wider than a tight-cropped file, so auditing it would
    # certify an 89 mm figure that ships at ~80 mm.
    target = theme.width_mm(spec.get("span", "single"))
    geometry = export_geometry(fig, theme)
    width_mm = geometry["width_mm"]
    detail = f"export box {width_mm:.2f}mm (target {target:.1f}mm)"
    png = (figure.files or {}).get("png")
    if png and Path(png).exists():
        with Image.open(png) as im:
            dpi = im.info.get("dpi", (fig.dpi, fig.dpi))[0] or fig.dpi
            width_mm = im.width / float(dpi) * MM_PER_INCH
        detail = f"exported PNG {im.width}px = {width_mm:.2f}mm (target {target:.1f}mm)"
    if geometry["overflows_width"]:
        detail += (f"; artists span {geometry['tight_width_mm']:.1f}mm and exceed the "
                   f"{geometry['designed_width_mm']:.1f}mm canvas")
    add("width_mm", abs(width_mm - target) <= 0.5 and not geometry["overflows_width"], detail)

    # 6. DPI
    add("dpi", fig.dpi >= 600, f"{fig.dpi:.0f} dpi (limit 600)")

    # 7. chartjunk
    junk_ok, junk_detail = True, []
    for a in fig.axes:
        for side in ("top", "right"):
            if a.spines[side].get_visible():
                junk_ok = False
                junk_detail.append(f"{side} spine visible")
        if any(t.gridline.get_visible() for t in a.xaxis.majorTicks):
            junk_ok = False
            junk_detail.append("grid on")
    add("chartjunk", junk_ok, "; ".join(junk_detail) or "clean (no spines/grid)")

    # 8. colorblind simulation
    colors = _series_colors(fig, figure)
    if len(colors) >= 2:
        for name, dist, pair in simulate_cvd(colors):
            add(f"colorblind_{name}", dist >= _CVD_MIN_DISTANCE,
                f"min pairwise distance {dist:.3f} (limit {_CVD_MIN_DISTANCE}), closest {pair}")
    else:
        add("colorblind", True, "single series; no categorical confusion")

    return results


def all_passed(results: list[tuple[str, bool, str]]) -> bool:
    return all(passed for _, passed, _ in results)


def to_jsonable(results: list[tuple[str, bool, str]]) -> list[dict]:
    return [{"rule": r, "passed": p, "detail": d} for r, p, d in results]