"""Renderers: spec re-render determinism, exact-p, brackets, thread-safety."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from narrative.templates import figure_caption
from tests.fixtures.stats_fixture import build_dose, build_plate
from viz import renderers as R
from viz.export import buffer_hash
from viz.themes import get_theme


@pytest.fixture(scope="module")
def plate():
    return build_plate()


@pytest.fixture(scope="module")
def dose():
    return build_dose()


def test_format_p_exact():
    assert R.format_p(0.0001) == "p<0.001"
    assert R.format_p(0.0) == "p<0.001"
    assert R.format_p(0.001) == "p=0.001"
    assert R.format_p(0.05) == "p=0.05"
    assert R.format_p(0.0234) == "p=0.0234"
    assert R.format_p(0.12345) == "p=0.123"  # 3 significant figures


@pytest.mark.parametrize("kind", ["timecourse", "groups", "heatmap"])
def test_plate_renderers_rerender_match(plate, kind):
    d, s = plate
    th = get_theme("nature")
    cap = figure_caption(kind, d, s, 1)
    fig, mf = R.RENDERERS[kind](s, d, th, caption=cap)
    h1 = buffer_hash(mf)
    fig2, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == h1
    assert fig.spec["kind"] == kind
    assert fig.width_mm == pytest.approx(89.0, abs=0.5)


def test_dose_renderer_rerender_match(dose):
    d, s = dose
    th = get_theme("nature")
    fig, mf = R.render_dose(s, d, th, caption=figure_caption("dose_response", d, s, 4))
    fig2, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == buffer_hash(mf)
    assert fig.spec["data"]["fit"]["ec50"] > 0


def test_spec_is_rich_enough(plate):
    d, s = plate
    fig, _ = R.render_groups(s, d, get_theme("nature"), caption="x")
    spec = fig.spec
    for key in ("kind", "template", "data", "labels", "units", "n",
                "replicate_type", "error", "palette", "fonts", "lines"):
        assert key in spec
    assert spec["n"] == 3
    assert spec["replicate_type"] == "biological"


def test_significance_bracket_present(plate):
    d, s = plate
    fig, mf = R.render_groups(s, d, get_theme("nature"), caption="x")
    texts = [t.get_text() for t in mf.findobj(match=__import__("matplotlib.text", fromlist=["Text"]).Text)]
    assert any(t.startswith("p=") or t.startswith("p<") for t in texts)


@pytest.mark.parametrize("template", ["nature", "acs", "ieee"])
def test_all_templates_render(plate, template):
    d, s = plate
    th = get_theme(template)
    fig, mf = R.render_timecourse(s, d, th, caption="x")
    assert fig.template == template
    assert fig.width_mm == pytest.approx(th.single_mm, abs=0.5)
    assert buffer_hash(mf)  # renders without error


def test_thread_safety_identical_hashes(plate):
    """Concurrent renders must equal sequential renders (no global-state race)."""
    d, s = plate
    th = get_theme("nature")
    seq = buffer_hash(R.render_timecourse(s, d, th, caption="x")[1])

    def work(_):
        return buffer_hash(R.render_timecourse(s, d, th, caption="x")[1])

    with ThreadPoolExecutor(max_workers=4) as ex:
        hashes = list(ex.map(work, range(8)))
    assert all(h == seq for h in hashes)