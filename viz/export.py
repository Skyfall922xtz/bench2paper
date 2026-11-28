"""Deterministic figure exports.

Formats: PNG (600 dpi), SVG, PDF, TIFF (LZW, 600 dpi via ``pil_kwargs``).
All use ``bbox_inches="tight"`` with a fixed pad.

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

from viz.themes import RENDER_LOCK, Theme, theme_rcparams

FORMATS = ("png", "svg", "pdf", "tiff")


def buffer_hash(fig: MplFigure, dpi: int = 600) -> str:
    """SHA-256 of the rendered RGBA pixel buffer at a fixed DPI."""
    if not isinstance(fig.canvas, FigureCanvasAgg):
        FigureCanvasAgg(fig)  # savefig may have swapped in a vector canvas
    with RENDER_LOCK:
        fig.set_dpi(dpi)
        fig.canvas.draw()
        buf = np.asarray(fig.canvas.buffer_rgba())
    return hashlib.sha256(buf.tobytes()).hexdigest()


def export_figure(fig: MplFigure, out_dir: str | Path, stem: str, theme: Theme,
                  dpi: int = 600) -> dict[str, str]:
    """Write all four formats; return ``{format: path}``."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pad = theme.pad_inches
    tight = dict(bbox_inches="tight", pad_inches=pad)
    paths: dict[str, str] = {}

    # Scope the theme rcParams during export too (svg.hashsalt, pdf.fonttype,
    # savefig.dpi); serialize with the render lock so concurrent jobs don't race.
    with RENDER_LOCK, mpl.rc_context(theme_rcparams(theme)):
        png = out_dir / f"{stem}.png"
        fig.savefig(png, dpi=dpi, metadata={"Date": None}, **tight)
        paths["png"] = str(png)

        svg = out_dir / f"{stem}.svg"
        fig.savefig(svg, metadata={"Date": None}, **tight)
        paths["svg"] = str(svg)

        pdf = out_dir / f"{stem}.pdf"
        fig.savefig(pdf, metadata={"CreationDate": None, "ModDate": None}, **tight)
        paths["pdf"] = str(pdf)

        tiff = out_dir / f"{stem}.tiff"
        fig.savefig(tiff, dpi=dpi, pil_kwargs={"compression": "tiff_lzw"}, **tight)
        paths["tiff"] = str(tiff)

    return paths


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()