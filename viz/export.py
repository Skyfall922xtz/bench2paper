"""Deterministic figure exports.

Formats: PNG (600 dpi), SVG, PDF, TIFF (LZW, 600 dpi via ``pil_kwargs``).

The exported artifact is the journal deliverable, so it is laid out to the
journal box, not to the artists.  ``bbox_inches="tight"`` on its own crops the
margins away and ships a "89 mm" Nature figure at ~80 mm.  Here the artists are
centred in the canvas and the export box spans the full designed width (the
height stays tight plus the theme pad), so the artifact is exactly as wide as
the journal asked.  ``export_geometry`` reports the dimensions of the artifact
that will be written, so compliance audits the real deliverable.

Nondeterminism is stripped:
  * PNG/SVG ``metadata={"Date": None}``
  * PDF ``CreationDate``/``ModDate`` removed
  * a fixed ``svg.hashsalt`` (set in :func:`viz.themes.theme_rcparams`)

Reproducibility is verified by hashing the rendered *pixel buffer*, never the
output file (file containers carry timestamps/compression that vary).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import matplotlib as mpl
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure as MplFigure
from matplotlib.transforms import Bbox

from viz.themes import MM_PER_INCH, RENDER_LOCK, Theme, theme_rcparams

FORMATS = ("png", "svg", "pdf", "tiff")


def _ensure_agg(fig: MplFigure) -> None:
    # savefig swaps in a vector canvas for SVG/PDF; drawing needs the Agg one.
    if not isinstance(fig.canvas, FigureCanvasAgg):
        FigureCanvasAgg(fig)


def buffer_hash(fig: MplFigure, dpi: int = 600) -> str:
    """SHA-256 of the rendered RGBA pixel buffer at a fixed DPI."""
    _ensure_agg(fig)
    with RENDER_LOCK:
        fig.set_dpi(dpi)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())
    return hashlib.sha256(buf.tobytes()).hexdigest()


def _tight_bbox(fig: MplFigure) -> Bbox:
    """Bounding box of all artists, in inches (the box ``bbox_inches="tight"`` uses)."""
    _ensure_agg(fig)
    fig.canvas.draw()
    return fig.get_tightbbox(fig.canvas.get_renderer())


def center_artists(fig: MplFigure) -> None:
    """Shift the axes so the artists are horizontally centred in the canvas.

    With the content centred, exporting the full canvas width yields symmetric
    margins and an artifact that is exactly the designed width.  Idempotent.
    """
    tight = _tight_bbox(fig)
    width = float(fig.get_size_inches()[0])
    # Halve the difference between the free room on the right and on the left.
    shift = ((width - tight.x1) - tight.x0) / 2.0
    if abs(shift) < 1e-9:
        return
    for ax in fig.axes:
        pos = ax.get_position()
        ax.set_position([pos.x0 + shift / width, pos.y0, pos.width, pos.height])


def export_bbox(fig: MplFigure, theme: Theme) -> Bbox:
    """Export box in inches: the full designed width, tight height plus the pad."""
    tight = _tight_bbox(fig)
    pad = theme.pad_inches
    width, height = (float(v) for v in fig.get_size_inches())
    return Bbox.from_extents(0.0, max(tight.y0 - pad, 0.0), width, min(tight.y1 + pad, height))


def export_geometry(fig: MplFigure, theme: Theme) -> dict:
    """Dimensions (mm) of the artifact ``export_figure`` will write."""
    tight = _tight_bbox(fig)
    bbox = export_bbox(fig, theme)
    designed = float(fig.get_size_inches()[0]) * MM_PER_INCH
    tight_mm = tight.width * MM_PER_INCH
    return {
        "width_mm": bbox.width * MM_PER_INCH,
        "height_mm": bbox.height * MM_PER_INCH,
        "designed_width_mm": designed,
        "tight_width_mm": tight_mm,
        # Artists wider than the canvas cannot be centred: the journal box would
        # clip them, which compliance must report rather than hide.
        "overflows_width": bool(tight.width > float(fig.get_size_inches()[0]) + 1e-6),
    }


def export_figure(fig: MplFigure, out_dir: str | Path, stem: str, theme: Theme,
                  dpi: int = 600) -> dict[str, str]:
    """Write all four formats; return ``{format: path}``.

    Every format shares one export box (full designed width, tight height plus a
    fixed pad) so PNG, SVG, PDF and TIFF are the same figure at the same size.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}

    # Scope the theme rcParams during export too (svg.hashsalt, pdf.fonttype,
    # savefig.dpi); serialize with the render lock so concurrent jobs don't race.
    with RENDER_LOCK, mpl.rc_context(theme_rcparams(theme)):
        center_artists(fig)
        bbox = export_bbox(fig, theme)

        png = out_dir / f"{stem}.png"
        fig.savefig(png, dpi=dpi, metadata={"Date": None}, bbox_inches=bbox)
        paths["png"] = str(png)

        svg = out_dir / f"{stem}.svg"
        fig.savefig(svg, metadata={"Date": None}, bbox_inches=bbox)
        paths["svg"] = str(svg)

        pdf = out_dir / f"{stem}.pdf"
        fig.savefig(pdf, metadata={"CreationDate": None, "ModDate": None}, bbox_inches=bbox)
        paths["pdf"] = str(pdf)

        tiff = out_dir / f"{stem}.tiff"
        fig.savefig(tiff, dpi=dpi, pil_kwargs={"compression": "tiff_lzw"}, bbox_inches=bbox)
        paths["tiff"] = str(tiff)

    return paths


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()
