"""Narrative: deterministic, journal-voice, honest pseudo-replication, no LLM."""

from narrative import templates as N
from tests.fixtures.stats_fixture import build_dose, build_plate


def test_methods_has_required_facts():
    d, s = build_plate()
    m = N.methods_paragraph(d, s)
    assert "n = 3" in m
    assert "biological" in m
    assert "SEM" in m
    assert "two-way ANOVA" in m
    assert "Tukey" in m
    assert "F(1,20)" in m


def test_methods_pseudoreplication_uses_honest_endpoint():
    d, s = build_plate()
    m = N.methods_paragraph(d, s)
    # honest endpoint p=0.204 (ns), not the omnibus p=0.00492
    assert "p=0.204" in m
    assert "pseudo-replication" in m


def test_methods_deterministic():
    d, s = build_plate()
    assert N.methods_paragraph(d, s) == N.methods_paragraph(d, s)


def test_captions_state_n_and_error():
    d, s = build_plate()
    for kind in ("timecourse", "groups", "heatmap"):
        cap = N.figure_caption(kind, d, s, 1)
        assert "n =" in cap
    assert "SEM" in N.figure_caption("timecourse", d, s, 1)
    assert "IQR" in N.figure_caption("groups", d, s, 2)


def test_dose_caption_has_ec50_ci():
    d, s = build_dose()
    cap = N.figure_caption("dose_response", d, s, 4)
    assert "EC50" in cap and "95% CI" in cap and "R²" in cap


def test_results_draft():
    d, s = build_plate()
    r = N.results_draft(d, s)
    assert "two-way ANOVA" in r
    assert "partial eta squared" in r


def test_build_report():
    d, s = build_plate()
    figs = []
    from viz import renderers as R
    from viz.themes import get_theme
    for kind in ("timecourse", "groups", "heatmap"):
        f, _ = R.RENDERERS[kind](s, d, get_theme("nature"),
                                 caption=N.figure_caption(kind, d, s, 1))
        figs.append(f)
    rep = N.build_report(d, s, figs)
    assert rep.methods and rep.results
    assert len(rep.captions) == 3