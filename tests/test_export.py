"""Deterministic exports: formats, TIFF LZW, stripped metadata, buffer hashing."""

import hashlib

import numpy as np
from PIL import Image

from tests.fixtures.stats_fixture import build_plate
from viz import renderers as R
from viz.export import buffer_hash, export_figure, file_sha256
from viz.themes import get_theme


def _fig():
    d, s = build_plate()
    return R.render_timecourse(s, d, get_theme("nature"), caption="Data are mean ± SEM (n = 6 biological replicates).")


def test_all_four_formats(tmp_path):
    fig, mf = _fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    assert set(paths) == {"png", "svg", "pdf", "tiff"}
    for p in paths.values():
        assert file_sha256(p)


def test_tiff_is_lzw(tmp_path):
    fig, mf = _fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    with Image.open(paths["tiff"]) as im:
        assert im.info.get("compression") == "tiff_lzw"


def test_png_date_stripped(tmp_path):
    fig, mf = _fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    with Image.open(paths["png"]) as im:
        assert "Date" not in im.info
        assert "Creation Time" not in im.info


def test_png_is_600_dpi(tmp_path):
    fig, mf = _fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    with Image.open(paths["png"]) as im:
        dpi = im.info.get("dpi", (0, 0))
        assert round(dpi[0]) == 600


def test_buffer_hash_is_pixel_based(tmp_path):
    fig, mf = _fig()
    h = buffer_hash(mf)
    mf.set_dpi(600)
    mf.canvas.draw()
    expect = hashlib.sha256(np.asarray(mf.canvas.buffer_rgba()).tobytes()).hexdigest()
    assert h == expect


def test_export_determinism(tmp_path):
    fig, mf = _fig()
    a = export_figure(mf, tmp_path / "a", fig.id, get_theme("nature"))
    b = export_figure(mf, tmp_path / "b", fig.id, get_theme("nature"))
    # SVG is fully deterministic (fixed hashsalt, no Date)
    assert file_sha256(a["svg"]) == file_sha256(b["svg"])
    assert buffer_hash(mf) == buffer_hash(mf)