"""Compliance: artist rules pass on good figures, fail on injected defects."""

import pytest

from narrative.templates import figure_caption
from qc import compliance as C
from tests.fixtures.stats_fixture import build_dose, build_plate
from viz import renderers as R
from viz.themes import get_theme


def _render(kind, stats, design, template="nature"):
    th = get_theme(template)
    cap = figure_caption(kind, design, stats, 1)
    return R.RENDERERS[kind](stats, design, th, caption=cap)


@pytest.mark.parametrize("kind", ["timecourse", "groups", "heatmap"])
def test_good_figures_pass(kind):
    d, s = build_plate()
    fig, mf = _render(kind, s, d)
    res = C.check_figure(mf, fig, get_theme("nature"))
    assert C.all_passed(res), [r for r in res if not r[1]]


def test_dose_passes():
    d, s = build_dose()
    fig, mf = _render("dose_response", s, d)
    assert C.all_passed(C.check_figure(mf, fig, get_theme("nature")))


def test_min_font_failure():
    d, s = build_plate()
    fig, mf = _render("timecourse", s, d)
    mf.axes[0].text(0.5, 0.5, "tiny", fontsize=2.0)  # below 5pt limit
    res = dict((r, p) for r, p, _ in C.check_figure(mf, fig, get_theme("nature")))
    assert res["min_font_pt"] is False


def test_axis_units_failure():
    d, s = build_plate()
    fig, mf = _render("timecourse", s, d)
    mf.axes[0].set_ylabel("")  # strip the unit-bearing label
    res = dict((r, p) for r, p, _ in C.check_figure(mf, fig, get_theme("nature")))
    assert res["axis_units"] is False


def test_n_and_replicate_failure():
    d, s = build_plate()
    th = get_theme("nature")
    fig, mf = R.render_timecourse(s, d, th, caption="No sample size here.")
    res = dict((r, p) for r, p, _ in C.check_figure(mf, fig, th))
    assert res["n_and_replicate"] is False


def test_error_bars_failure_when_caption_silent():
    d, s = build_plate()
    th = get_theme("nature")
    fig, mf = R.render_timecourse(s, d, th, caption="n = 6 biological replicates.")
    res = dict((r, p) for r, p, _ in C.check_figure(mf, fig, th))
    assert res["error_bars"] is False  # artists present but caption lacks error definition


def test_colorblind_simulation_okabe_ito():
    colors = list(get_theme("nature").palette[:4])
    for name, dist, pair in C.simulate_cvd(colors, "timecourse"):
        assert dist >= C._CVD_MIN_DISTANCE, (name, dist, pair)


def test_colorblind_reduces_separation():
    # red vs green are far apart normally but collapse toward each other under
    # deuteranopia -- the simulation must reduce their separation.
    import numpy as np
    colors = ["#FF0000", "#00FF00"]
    normal = float(np.linalg.norm(C._hex_to_rgb01(colors[0]) - C._hex_to_rgb01(colors[1])))
    deutan = next(d for n, d, _ in C.simulate_cvd(colors, "groups") if n == "deuteranopia")
    assert deutan < normal


def test_results_jsonable():
    d, s = build_plate()
    fig, mf = _render("groups", s, d)
    res = C.check_figure(mf, fig, get_theme("nature"))
    js = C.to_jsonable(res)
    assert all(set(r) == {"rule", "passed", "detail"} for r in js)