"""Theme presets: dimensions, palette, house rules, and thread-safety."""

import matplotlib as mpl

from viz.themes import (
    OKABE_ITO,
    PRESETS,
    get_theme,
    new_figure,
    series_colors,
    style_axes,
    theme_rcparams,
)


def test_journal_dimensions():
    assert get_theme("nature").single_mm == 89.0
    assert get_theme("nature").double_mm == 183.0
    assert get_theme("acs").single_mm == 82.5
    assert get_theme("acs").double_mm == 177.8
    assert get_theme("ieee").single_mm == 88.9
    assert get_theme("ieee").double_mm == 181.9


def test_font_and_line_ranges():
    n = get_theme("nature")
    assert 5.0 <= n.min_font_pt <= n.max_font_pt <= 7.0
    assert 0.25 <= n.axis_lw <= 0.5
    assert 0.25 <= n.data_lw <= 0.5


def test_okabe_ito_palette():
    assert len(OKABE_ITO) == 8
    assert "#0072B2" in OKABE_ITO and "#D55E00" in OKABE_ITO
    assert series_colors(get_theme("nature"), 3) == list(OKABE_ITO[:3])


def test_unknown_template_raises():
    try:
        get_theme("science")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_no_global_rcparams_mutation():
    before = dict(mpl.rcParams)
    th = get_theme("ieee")
    fig, ax = new_figure(th, "single")
    style_axes(ax, th)
    # building a figure must NOT touch global state (thread-safety)
    assert dict(mpl.rcParams) == before
    assert fig.dpi == 600


def test_house_rules_spines_and_grid():
    th = get_theme("nature")
    fig, ax = new_figure(th)
    style_axes(ax, th)
    assert not ax.spines["top"].get_visible()
    assert not ax.spines["right"].get_visible()
    assert not any(t.gridline.get_visible() for t in ax.xaxis.majorTicks)


def test_rcparams_determinism_settings():
    rc = theme_rcparams(get_theme("nature"))
    assert rc["svg.hashsalt"] == "bench2paper"
    assert rc["pdf.fonttype"] == 42
    assert rc["axes.spines.top"] is False


def test_fonts_field_naming():
    # PM nit: field is `fonts` (not the confusing `sans` for IEEE serif)
    assert get_theme("ieee").font_family == "serif"
    assert "DejaVu Serif" in get_theme("ieee").fonts
    assert all(hasattr(t, "fonts") for t in PRESETS.values())