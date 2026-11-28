"""Journal figure themes.

One renderer, many journals: Nature / ACS / IEEE are *parameter presets* on the
same code path (a :class:`Theme`), never separate renderers.

House rules baked into every preset:
  * Okabe-Ito colorblind-safe palette.
  * No top / right spines.
  * No grid by default.
  * Sizes in millimetres; fonts in points; lines in points.

Thread-safety: figures are built with the object-oriented ``Figure`` +
``FigureCanvasAgg`` API and a *scoped* ``rc_context`` -- never ``pyplot`` and
never global ``rcParams`` mutation -- so concurrent jobs cannot race on shared
matplotlib state and every render is deterministic.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import matplotlib as mpl
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.figure import Figure

# Shared render lock: rendering AND export/draw are serialized so concurrent
# jobs cannot race on matplotlib's transient global state (font cache, etc.).
# Reentrant so a locked path may safely call another locked helper.
RENDER_LOCK = threading.RLock()

# Okabe & Ito (2008) universal-design palette.
OKABE_ITO: tuple[str, ...] = (
    "#0072B2",  # blue
    "#D55E00",  # vermillion
    "#009E73",  # bluish green
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#CC79A7",  # reddish purple
    "#F0E442",  # yellow
    "#000000",  # black
)

MM_PER_INCH = 25.4


@dataclass(frozen=True)
class Theme:
    name: str
    single_mm: float
    double_mm: float
    font_family: str
    fonts: tuple[str, ...]  # font fallback list (sans or serif per font_family)
    base_pt: float
    tick_pt: float
    label_pt: float
    title_pt: float
    min_font_pt: float
    max_font_pt: float
    axis_lw: float
    data_lw: float
    error_lw: float
    marker_size: float
    dpi: int = 600
    pad_inches: float = 0.02
    grid: bool = False
    top_spine: bool = False
    right_spine: bool = False
    palette: tuple[str, ...] = OKABE_ITO

    def width_mm(self, span: str = "single") -> float:
        if span == "double":
            return self.double_mm
        if span == "single":
            return self.single_mm
        raise ValueError(f"unknown span {span!r}")


# Fonts: matplotlib ships DejaVu Sans/Serif, so forcing them guarantees identical
# font metrics (and thus identical pixel-buffer hashes) on every machine/OS.
# System fonts (Helvetica/Arial/Times) vary by platform and would break
# cross-machine reproducibility, so they are deliberately not preferred.
NATURE = Theme(
    name="nature",
    single_mm=89.0,
    double_mm=183.0,
    font_family="sans-serif",
    fonts=("DejaVu Sans",),
    base_pt=7.0,
    tick_pt=6.0,
    label_pt=7.0,
    title_pt=7.0,
    min_font_pt=5.0,
    max_font_pt=7.0,
    axis_lw=0.5,
    data_lw=0.5,
    error_lw=0.4,
    marker_size=3.0,
)

ACS = Theme(
    name="acs",
    single_mm=82.5,   # 3.25 in
    double_mm=177.8,  # 7.0 in
    font_family="sans-serif",
    fonts=("DejaVu Sans",),
    base_pt=8.0,
    tick_pt=7.0,
    label_pt=8.0,
    title_pt=8.0,
    min_font_pt=6.0,
    max_font_pt=10.0,
    axis_lw=0.75,
    data_lw=0.75,
    error_lw=0.6,
    marker_size=3.5,
)

IEEE = Theme(
    name="ieee",
    single_mm=88.9,   # 3.5 in
    double_mm=181.9,  # 7.16 in
    font_family="serif",
    fonts=("DejaVu Serif",),
    base_pt=8.0,
    tick_pt=7.0,
    label_pt=8.0,
    title_pt=8.0,
    min_font_pt=6.0,
    max_font_pt=10.0,
    axis_lw=0.75,
    data_lw=0.75,
    error_lw=0.6,
    marker_size=3.5,
)

PRESETS: dict[str, Theme] = {"nature": NATURE, "acs": ACS, "ieee": IEEE}


def get_theme(name: str) -> Theme:
    try:
        return PRESETS[name.lower()]
    except KeyError:
        raise ValueError(f"unknown template {name!r}; choose from {sorted(PRESETS)}") from None


def theme_rcparams(theme: Theme) -> dict:
    """rcParams for a *scoped* ``mpl.rc_context`` (no global mutation).

    Determinism: a fixed ``svg.hashsalt`` removes random SVG clip-path ids.
    """
    return {
        "font.family": theme.font_family,
        "font.sans-serif": list(theme.fonts),
        "font.serif": list(theme.fonts),
        "font.size": theme.base_pt,
        "axes.titlesize": theme.title_pt,
        "axes.labelsize": theme.label_pt,
        "xtick.labelsize": theme.tick_pt,
        "ytick.labelsize": theme.tick_pt,
        "legend.fontsize": theme.tick_pt,
        "axes.linewidth": theme.axis_lw,
        "lines.linewidth": theme.data_lw,
        "lines.markersize": theme.marker_size,
        "xtick.major.width": theme.axis_lw,
        "ytick.major.width": theme.axis_lw,
        "xtick.major.size": 2.0,
        "ytick.major.size": 2.0,
        "axes.spines.top": theme.top_spine,
        "axes.spines.right": theme.right_spine,
        "axes.grid": theme.grid,
        "grid.linewidth": 0.25,
        "svg.hashsalt": "bench2paper",
        "savefig.dpi": theme.dpi,
        "figure.dpi": theme.dpi,
        "pdf.fonttype": 42,   # editable TrueType, journal-friendly
        "ps.fonttype": 42,
        "axes.unicode_minus": False,
    }


def new_figure(theme: Theme, span: str = "single", height_mm: float | None = None):
    """OO figure + axes sized in millimetres at the theme DPI.

    No pyplot, no global state: the figure owns its own Agg canvas, so renders
    are isolated and thread-safe.
    """
    w_mm = theme.width_mm(span)
    h_mm = height_mm if height_mm is not None else w_mm * 0.72
    fig = Figure(figsize=(w_mm / MM_PER_INCH, h_mm / MM_PER_INCH), dpi=theme.dpi)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)
    return fig, ax


def style_axes(ax, theme: Theme) -> None:
    """Enforce house rules on an axes (idempotent, explicit sizes)."""
    ax.spines["top"].set_visible(theme.top_spine)
    ax.spines["right"].set_visible(theme.right_spine)
    ax.spines["left"].set_linewidth(theme.axis_lw)
    ax.spines["bottom"].set_linewidth(theme.axis_lw)
    ax.grid(theme.grid)
    ax.tick_params(width=theme.axis_lw, labelsize=theme.tick_pt)


def diverging_cmap() -> LinearSegmentedColormap:
    """Colorblind-safe diverging map (blue -> neutral -> vermillion) for z-scores."""
    return LinearSegmentedColormap.from_list(
        "b2p_diverging", ["#0072B2", "#F7F7F7", "#D55E00"], N=256
    )


def series_colors(theme: Theme, k: int) -> list[str]:
    """First ``k`` palette colors, cycling if needed."""
    return [theme.palette[i % len(theme.palette)] for i in range(k)]