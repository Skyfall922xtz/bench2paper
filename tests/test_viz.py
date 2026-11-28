"""P3 figure engine test suite (canonical ``tests/test_viz.py``).

The renderer fixtures are the REAL production ``Stats`` (P1 ingest -> P2
analyze_ingest on the canonical ``data/`` files).  Templates are therefore
validated against the shape P2 actually emits -- a hand-built fixture with its
own conventions is what let the manuscript drift from the engine.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.container import ErrorbarContainer
from matplotlib.text import Text
from PIL import Image

from contracts import (
    Bundle,
    Comparison,
    ComplianceCheck,
    Design,
    Figure,
    Report,
    Stats,
    Timepoint,
    from_dict,
    to_dict,
    to_json,
)
from narrative import templates as N
from pipeline.figure import hashes_for, run_figure, source_from_instrument
from qc import compliance as C
from tests.fixtures import stats_fixture as F
from viz import renderers as R
from viz.export import buffer_hash, export_figure, export_geometry, file_sha256
from viz.themes import (
    OKABE_ITO,
    PRESETS,
    get_theme,
    new_figure,
    series_colors,
    style_axes,
    theme_rcparams,
)

REPO = Path(__file__).resolve().parent.parent
NATURE = get_theme("nature")


# =========================================================================== #
# Themes
# =========================================================================== #
def test_journal_dimensions():
    assert get_theme("nature").single_mm == 89.0
    assert get_theme("nature").double_mm == 183.0
    assert get_theme("acs").single_mm == 82.5
    assert get_theme("ieee").single_mm == 88.9


def test_font_and_line_ranges():
    n = get_theme("nature")
    assert 5.0 <= n.min_font_pt <= n.max_font_pt <= 7.0
    assert 0.25 <= n.axis_lw <= 0.5


def test_okabe_ito_palette():
    assert len(OKABE_ITO) == 8
    assert series_colors(get_theme("nature"), 3) == list(OKABE_ITO[:3])


def test_no_global_rcparams_mutation():
    before = dict(mpl.rcParams)
    th = get_theme("ieee")
    fig, ax = new_figure(th, "single")
    style_axes(ax, th)
    assert dict(mpl.rcParams) == before  # thread-safety: no global mutation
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


def test_fonts_field_naming():
    assert get_theme("ieee").font_family == "serif"
    assert "DejaVu Serif" in get_theme("ieee").fonts
    assert all(hasattr(t, "fonts") for t in PRESETS.values())


# =========================================================================== #
# Fixtures: the production engine on the canonical data
# =========================================================================== #
@pytest.fixture(scope="module")
def plate():
    return F.build("plate")


@pytest.fixture(scope="module")
def qpcr():
    return F.build("qpcr")


@pytest.fixture(scope="module")
def dose():
    return F.build("dose")


def test_fixture_is_the_production_engine():
    # No second statistics engine: the fixture IS ingest -> P2 on canonical data.
    assert not any(name.startswith("_two_way") or name == "curve_fit"
                   for name in dir(F))
    _, via_helper = source_from_instrument(REPO / "data" / "plate_run_07.xlsx")
    _, via_fixture = F.build_plate()
    assert via_helper.p == via_fixture.p
    assert via_helper.alt.p == via_fixture.alt.p


def test_canonical_pseudoreplication_flip(plate):
    d, s = plate
    assert s.alt is not None and s.alt.p < 0.05       # naive well-level: significant
    assert s.p > 0.05                                 # honest mixed model: not
    assert s.p == pytest.approx(0.202, abs=5e-3)      # AGENTS.md: mixed p ~ 0.202
    assert s.alt.p == pytest.approx(0.00725, abs=5e-5)


def test_plate_replication_structure(plate):
    d, s = plate
    assert s.test == "mixed linear model"
    assert d.replication.n_bio == 6 and d.replication.n_tech == 4
    assert s.n_used == 24                 # observations, NOT the biological n
    assert [g.n for g in s.groups] == [3, 3]  # 3 mice per arm
    assert len(s.plate) == 34             # 24 samples + 8 standards + 2 blanks
    assert len(s.timecourse) == 1         # the production plate is analysed at T24


def test_plate_build_is_byte_stable():
    a = to_dict(F.build_plate()[1])
    b = to_dict(F.build_plate()[1])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_dose_fit_from_engine(dose):
    d, s = dose
    fit = s.dose_fit
    assert fit.r2 > 0.99
    assert 0.3 < fit.ec50 < 3.0
    assert 0.5 < abs(fit.hill) < 2.0
    lo, hi = fit.ec50_ci
    assert lo < fit.ec50 < hi
    assert np.asarray(fit.cov).shape == (4, 4)
    assert len(s.dose_points) == 12 and all(p.n == 3 for p in s.dose_points)
    assert s.dose_unit == "μM"


def test_stats_json_round_trip(plate, dose):
    _, s = plate
    s2 = from_dict(Stats, json.loads(to_json(s)))
    assert s2.n_used == s.n_used and s2.p == s.p
    assert s2.alt is not None and s2.alt.p == s.alt.p
    assert len(s2.plate) == 34
    _, ds = dose
    ds2 = from_dict(Stats, json.loads(to_json(ds)))
    assert ds2.dose_fit is not None and ds2.dose_fit.ec50 == ds.dose_fit.ec50


# =========================================================================== #
# Replicate vocabulary
# =========================================================================== #
def test_replicate_nouns_follow_the_design(plate, qpcr, dose):
    d, s = plate
    r = R.replicate_nouns(d, s)
    assert r == {"unit": "subject", "units": "subjects", "tech": "Well",
                 "techs": "wells", "n_tech": 4, "nested": True,
                 "level": "technical", "n_bio": 6}
    dq, sq = qpcr
    rq = R.replicate_nouns(dq, sq)
    assert rq["nested"] is False and rq["level"] == "biological" and rq["units"] == "subjects"
    dd, sd = dose
    rd = R.replicate_nouns(dd, sd)
    assert rd["nested"] is False and rd["units"] == "replicates"


def test_plotted_n_is_the_per_group_count(plate, qpcr, dose):
    _, s = plate
    assert R.plotted_n(s, "box") == (3,) and R.plotted_n(s, "line") == (3,)
    assert R.plotted_n(s, "heatmap") == (34,)
    assert R.plotted_n(qpcr[1], "box") == (8,)
    assert R.plotted_n(dose[1], "4pl") == (3,)
    assert R.n_text([3]) == "3" and R.n_text([3, 8]) == "3–8"


# =========================================================================== #
# Renderers
# =========================================================================== #
def test_format_p_exact_and_nullable():
    assert R.format_p(0.0001) == "p<0.001"
    assert R.format_p(0.001) == "p=0.001"
    assert R.format_p(0.12345) == "p=0.123"  # 3 significant figures
    assert R.format_p(None) == "p not reported"
    assert R.format_p(float("nan")) == "p not reported"


@pytest.mark.parametrize("kind", ["line", "box", "heatmap"])
def test_plate_renderers_rerender_match(plate, kind):
    d, s = plate
    fig, mf = R.RENDERERS[kind](s, d, NATURE, caption=N.figure_caption(kind, d, s, 1))
    h1 = buffer_hash(mf)
    _, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == h1
    assert fig.spec["kind"] == kind == fig.kind


def test_dose_renderer_rerender_match(dose):
    d, s = dose
    fig, mf = R.render_dose(s, d, NATURE, caption=N.figure_caption("4pl", d, s, 4))
    _, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == buffer_hash(mf)


def test_two_renders_identical_pixel_hash(plate):
    d, s = plate
    h1 = buffer_hash(R.render_timecourse(s, d, NATURE, caption="x")[1])
    h2 = buffer_hash(R.render_timecourse(s, d, NATURE, caption="x")[1])
    assert h1 == h2


def test_single_timepoint_is_not_a_degenerate_line(plate):
    d, s = plate
    fig, mf = R.render_timecourse(s, d, NATURE, caption="mean ± SEM, n = 3")
    ax = mf.axes[0]
    # one time point cannot form a course -> point + SEM error bar, one x tick
    assert any(isinstance(c, ErrorbarContainer) for c in ax.containers)
    assert len(ax.get_xticks()) == 1 and ax.get_xticks()[0] == pytest.approx(24.0)
    assert fig.spec["labels"]["x"] == "Time (h)"


def _timecourse(stats: Stats, k: int) -> Stats:
    base = stats.timecourse[0]
    tps = [Timepoint(t=24.0 + 2.0 * i,
                     groups=[replace(g, values=tuple(v + 0.05 * i for v in g.values))
                             for g in base.groups])
           for i in range(k)]
    return replace(stats, timecourse=tps)


def test_multi_timepoint_is_a_course_with_a_band(plate):
    d, s = plate
    fig, mf = R.render_timecourse(_timecourse(s, 5), d, NATURE, caption="mean ± SEM, n = 3")
    assert len(mf.axes[0].get_xticks()) >= 2
    assert any(isinstance(c, mpl.collections.PolyCollection) for c in mf.axes[0].collections)


def test_spec_records_the_true_replicate_count(plate):
    d, s = plate
    fig, _ = R.render_groups(s, d, NATURE, caption="x")
    assert fig.spec["n"] == 3                      # plotted per group, never n_used
    assert fig.spec["replicate_n"] == [3]
    assert fig.spec["n_observations"] == 24
    assert fig.spec["replicate_type"] == "technical"


def test_dimensionless_units_are_not_printed(plate, qpcr):
    d, s = plate
    fig, _ = R.render_groups(s, d, NATURE, caption="x")
    assert fig.spec["labels"]["y"] == "Abs 450"
    assert fig.spec["units"]["y"] == ""
    fig2, _ = R.render_timecourse(s, d, NATURE, caption="x")
    assert fig2.spec["labels"]["x"] == "Time (h)"   # unit taken from "Time [h]"
    fq, _ = R.render_groups(qpcr[1], qpcr[0], NATURE, caption="x")
    assert fq.spec["labels"]["y"] == "Ct"


def test_box_shows_the_pseudoreplication_flip_in_production(plate):
    d, s = plate
    # canonical mixed results carry ``alt`` and NO pairwise comparisons
    assert s.comparisons == [] and s.alt is not None
    _, mf = R.render_groups(s, d, NATURE, caption="x")
    texts = " ".join(t.get_text() for t in mf.findobj(match=Text))
    assert "naive p=0.00725 (wells)" in texts
    assert "honest p=0.202 (subjects)" in texts


def test_significance_bracket_present(plate):
    d, s = plate
    comp = Comparison(a="Vehicle", b="Drug", p=0.03, p_adj=0.03, test="t", significant=True)
    _, mf = R.render_groups(replace(s, comparisons=[comp]), d, NATURE, caption="x")
    texts = [t.get_text() for t in mf.findobj(match=Text)]
    assert "p=0.03" in texts
    # a comparison with no usable p value gets no bracket
    _, mf2 = R.render_groups(replace(s, comparisons=[replace(comp, p=None, p_adj=None)]),
                             d, NATURE, caption="x")
    assert "p=0.03" not in [t.get_text() for t in mf2.findobj(match=Text)]


def test_heatmap_rows_follow_the_wells(plate):
    d, s = plate
    fig, _ = R.render_heatmap(s, d, NATURE, caption="x")
    assert fig.spec["data"]["rows"] == list("ABCDEF")   # no empty G/H scaffold
    assert fig.spec["data"]["ncols"] == 8
    assert fig.spec["data"]["zref"] == "sample"         # scale set by sample wells


@pytest.mark.parametrize("template", ["nature", "acs", "ieee"])
def test_all_templates_render(plate, template):
    d, s = plate
    th = get_theme(template)
    fig, mf = R.render_timecourse(s, d, th, caption="x")
    assert fig.template == template
    assert fig.width_mm == pytest.approx(th.single_mm, abs=0.5)
    assert buffer_hash(mf)


def test_thread_safety_identical_hashes(plate):
    d, s = plate
    seq = buffer_hash(R.render_timecourse(s, d, NATURE, caption="x")[1])
    with ThreadPoolExecutor(max_workers=4) as ex:
        hashes = list(ex.map(lambda _: buffer_hash(R.render_timecourse(s, d, NATURE, caption="x")[1]), range(8)))
    assert all(h == seq for h in hashes)


def test_4pl_cov_roundtrip_band_invariant(dose):
    # contracts JSON round-trip loosens cov inner tuples to lists; the
    # delta-method CI band must be pixel-identical either way.
    d, s = dose
    _, mf_tuples = R.render_dose(s, d, NATURE, caption="x")
    _, mf_lists = R.render_dose(from_dict(Stats, json.loads(to_json(s))), d, NATURE, caption="x")
    assert buffer_hash(mf_tuples) == buffer_hash(mf_lists)


def test_4pl_delta_band_matches_numerical_reference(dose):
    # analytic delta-method gradient vs an independent finite-difference reference
    d, s = dose
    fit = s.dose_fit
    cov = np.asarray(fit.cov, dtype=float)
    params = [fit.bottom, fit.top, fit.ec50, fit.hill]
    for x in (0.1, 1.0, 10.0):
        g = R._fourpl_grad(np.array([x]), *params)[0]
        var_analytic = float(g @ cov @ g)
        eps, num = 1e-6, []
        for i in range(4):
            pp, pm = list(params), list(params)
            pp[i] += eps
            pm[i] -= eps
            num.append((R._fourpl(np.array([x]), *pp)[0] - R._fourpl(np.array([x]), *pm)[0]) / (2 * eps))
        var_num = float(np.array(num) @ cov @ np.array(num))
        assert abs(var_analytic - var_num) < 1e-5 * max(1.0, var_num)


# =========================================================================== #
# Exports: the artifact is the journal deliverable
# =========================================================================== #
def _png_width_mm(path):
    with Image.open(path) as im:
        dpi = im.info.get("dpi", (600, 600))[0]
        return im.width / dpi * 25.4


def test_all_four_formats(tmp_path, plate):
    d, s = plate
    fig, mf = R.render_timecourse(s, d, NATURE, caption="mean ± SEM, n = 3")
    paths = export_figure(mf, tmp_path, fig.id, NATURE)
    assert set(paths) == {"png", "svg", "pdf", "tiff"}
    for p in paths.values():
        assert file_sha256(p)


def test_tiff_is_lzw(tmp_path, plate):
    d, s = plate
    fig, mf = R.render_groups(s, d, NATURE, caption="x")
    paths = export_figure(mf, tmp_path, fig.id, NATURE)
    with Image.open(paths["tiff"]) as im:
        assert im.info.get("compression") == "tiff_lzw"


def test_png_date_stripped_and_600dpi(tmp_path, plate):
    d, s = plate
    fig, mf = R.render_groups(s, d, NATURE, caption="x")
    paths = export_figure(mf, tmp_path, fig.id, NATURE)
    with Image.open(paths["png"]) as im:
        assert "Date" not in im.info and "Creation Time" not in im.info
        assert round(im.info["dpi"][0]) == 600


def test_exported_artifact_is_the_journal_width(tmp_path, plate):
    # Regression (issue #14): tight-cropping shipped an "89 mm" figure at ~80 mm.
    d, s = plate
    for kind in ("line", "box", "heatmap"):
        fig, mf = R.RENDERERS[kind](s, d, NATURE, caption="x")
        paths = export_figure(mf, tmp_path / kind, fig.id, NATURE)
        assert _png_width_mm(paths["png"]) == pytest.approx(89.0, abs=0.5)
        assert export_geometry(mf, NATURE)["overflows_width"] is False


def test_svg_export_determinism(tmp_path, plate):
    d, s = plate
    fig, mf = R.render_timecourse(s, d, NATURE, caption="x")
    a = export_figure(mf, tmp_path / "a", fig.id, NATURE)
    b = export_figure(mf, tmp_path / "b", fig.id, NATURE)   # centering is idempotent
    assert file_sha256(a["svg"]) == file_sha256(b["svg"])
    assert file_sha256(a["png"]) == file_sha256(b["png"])


# =========================================================================== #
# Compliance
# =========================================================================== #
def _render(kind, stats, design, caption=None, template="nature"):
    th = get_theme(template)
    cap = caption if caption is not None else N.figure_caption(kind, design, stats, 1)
    return R.RENDERERS[kind](stats, design, th, caption=cap)


def _rules(results):
    return {rule: passed for rule, passed, _ in results}


def _details(results):
    return {rule: detail for rule, _, detail in results}


@pytest.mark.parametrize("kind", ["line", "box", "heatmap"])
def test_good_plate_figures_pass(kind, plate):
    d, s = plate
    fig, mf = _render(kind, s, d)
    res = C.check_figure(mf, fig, NATURE)
    assert C.all_passed(res), [r for r in res if not r[1]]


def test_good_qpcr_and_dose_figures_pass(qpcr, dose):
    fig, mf = _render("box", qpcr[1], qpcr[0])
    assert C.all_passed(C.check_figure(mf, fig, NATURE))
    fig, mf = _render("4pl", dose[1], dose[0])
    assert C.all_passed(C.check_figure(mf, fig, NATURE))


def test_min_font_failure(plate):
    d, s = plate
    fig, mf = _render("line", s, d)
    mf.axes[0].text(0.5, 0.5, "tiny", fontsize=2.0)
    assert _rules(C.check_figure(mf, fig, NATURE))["min_font_pt"] is False


def test_parenthesised_text_is_not_a_unit(plate):
    d, s = plate
    fig, mf = _render("line", s, d)
    fig.spec = dict(fig.spec, units={**fig.spec["units"], "y": "AU"})
    mf.axes[0].set_ylabel("Abs 450 (normalized)")   # parentheses, but not the unit
    assert _rules(C.check_figure(mf, fig, NATURE))["axis_units"] is False
    mf.axes[0].set_ylabel("Abs 450 (AU)")
    assert _rules(C.check_figure(mf, fig, NATURE))["axis_units"] is True


@pytest.mark.parametrize("caption", [
    "Figure 1. n = 3 biological replicates.",            # no dispersion term
    "Figure 1. Assembly of the protein complex.",        # "sem"/"ci" are substrings
    "Figure 1. Circadian rhythm; n = 3 replicates.",
])
def test_error_bars_must_be_defined_not_echoed(plate, caption):
    d, s = plate
    fig, mf = _render("line", s, d, caption=caption)
    assert _rules(C.check_figure(mf, fig, NATURE))["error_bars"] is False


def test_error_definition_is_kind_specific(plate):
    d, s = plate
    # a point plot whose caption only describes boxes does not define its error bars
    fig, mf = _render("line", s, d, caption="Figure 1. Boxes show IQR; n = 3 replicates.")
    assert _rules(C.check_figure(mf, fig, NATURE))["error_bars"] is False
    fig, mf = _render("box", s, d, caption="Figure 1. Mean ± SEM; n = 3 replicates.")
    assert _rules(C.check_figure(mf, fig, NATURE))["error_bars"] is False


def test_false_replicate_n_fails_compliance(plate):
    d, s = plate
    # 24 wells are plotted as 3 subjects per group: claiming n = 24 is the lie.
    fig, mf = _render("box", s, d,
                      caption="Figure 1. Mean ± SEM; n = 24 biological replicates per group.")
    assert _rules(C.check_figure(mf, fig, NATURE))["caption_n_matches_payload"] is False


def test_n_and_replicate_failure(plate):
    d, s = plate
    fig, mf = _render("line", s, d, caption="No sample size here, mean ± SEM.")
    assert _rules(C.check_figure(mf, fig, NATURE))["n_and_replicate"] is False


def test_width_audit_measures_the_exported_artifact(tmp_path, plate):
    d, s = plate
    fig, mf = _render("box", s, d)
    # before export: the export box, not the canvas, is audited
    assert "export box" in _details(C.check_figure(mf, fig, NATURE))["width_mm"]
    fig.files = export_figure(mf, tmp_path, fig.id, NATURE)
    res = C.check_figure(mf, fig, NATURE)
    assert _rules(res)["width_mm"] is True
    assert "exported PNG" in _details(res)["width_mm"]


def test_colorblind_simulation_okabe_ito():
    for name, dist, pair in C.simulate_cvd(list(OKABE_ITO[:4])):
        assert dist >= C._CVD_MIN_DISTANCE, (name, dist, pair)


def test_colorblind_reduces_separation():
    colors = ["#FF0000", "#00FF00"]
    normal = float(np.linalg.norm(C._hex_to_rgb01(colors[0]) - C._hex_to_rgb01(colors[1])))
    deutan = next(d for n, d, _ in C.simulate_cvd(colors) if n == "deuteranopia")
    assert deutan < normal


def test_compliance_jsonable(plate):
    d, s = plate
    fig, mf = _render("box", s, d)
    js = C.to_jsonable(C.check_figure(mf, fig, NATURE))
    assert all(set(r) == {"rule", "passed", "detail"} for r in js)


# =========================================================================== #
# Narrative: honest numbers (issue #14 P0)
# =========================================================================== #
def test_plate_methods_state_the_true_n_and_assumptions(plate):
    d, s = plate
    m = N.methods_paragraph(d, s)
    # 6 mice / 3 per arm with 4 technical wells each -- never "24 biological"
    assert "n = 3 subjects per group; 4 technical wells per subject" in m
    assert "24 observations from 6 subjects" in m
    assert "n = 24" not in m and "24 biological" not in m
    # a mixed model reports z, not an invented "stat"
    assert "mixed linear model (z = 1.28, p=0.202)" in m
    assert "Cohen's d (total SD) = 1.04" in m
    # numeric diagnostics are values; outcomes are stated in words
    assert "ICC = 0.99" in m
    assert "Shapiro–Wilk on residuals p=0.54, normality not rejected" in m
    assert "satisfied" not in m and "shapiro_p" not in m
    assert "treating wells as independent replicates gave p=0.00725" in m


def test_plate_caption_and_results_are_honest(plate):
    d, s = plate
    cap = N.figure_caption("box", d, s, 2)
    assert "n = 3 subjects per group" in cap and "n = 24" not in cap
    assert "Naive well-level analysis: p=0.00725" in cap
    res = N.results_draft(d, s)
    assert "non-significant" in res and "z = 1.28" in res
    assert "(p=0.202) is reported" in res


def test_qpcr_narrative(qpcr):
    d, s = qpcr
    m = N.methods_paragraph(d, s)
    assert "n = 8 biological subjects per group" in m      # 32 rows are NOT 32 replicates
    assert "n = 32" not in m
    assert "repeated observations per subject" in m
    assert "p<0.001" in m
    assert N.figure_caption("box", d, s, 1).count("n = 8") == 1


def test_dose_narrative_reads_dose_fit(dose):
    d, s = dose
    m = N.methods_paragraph(d, s)
    # statistic is an omnibus F (3.63e3) and must never appear as an EC50
    assert "EC50 = 0.941 μM (95% CI 0.862–1.03)" in m
    assert "3.63e+03" not in m
    assert "R² = 0.9971" in m
    assert "n = 3 biological replicates per dose level" in m
    assert "significant" not in N.results_draft(d, s)   # a fit is not a test


@pytest.mark.parametrize("mutation", [
    {"p": None},
    {"p": None, "effect_size": None},
    {"p": None, "effect_size": None, "ci": None, "df": (), "effect_name": ""},
    {"p": None, "effect_size": None, "comparisons": [], "ci": None,
     "assumptions": {"converged": False, "icc": 0.4}},
    {"p": None, "df": (None, 20.0)},
])
def test_nullable_statistics_do_not_crash(plate, mutation):
    d, s = plate
    s2 = replace(s, **mutation)
    methods = N.methods_paragraph(d, s2)
    results = N.results_draft(d, s2)
    for kind in ("line", "box", "heatmap"):
        cap = N.figure_caption(kind, d, s2, 1)
        assert cap.startswith("Figure 1.")
        R.RENDERERS[kind](s2, d, NATURE, caption=cap)
    assert "p not reported" in methods and "p not reported" in results
    assert "None" not in methods and "nan" not in methods


def test_methods_deterministic(plate):
    d, s = plate
    assert N.methods_paragraph(d, s) == N.methods_paragraph(d, s)


def test_build_report(plate):
    d, s = plate
    figs = [R.RENDERERS[k](s, d, NATURE, caption=N.figure_caption(k, d, s, i))[0]
            for i, k in enumerate(("line", "box", "heatmap"), 1)]
    rep = N.build_report(d, s, figs)
    assert rep.methods and rep.results and len(rep.captions) == 3


def test_narrative_4pl_reports_engine_ec50_and_r2():
    # Regression (honest numbers): the narrative must read dose_fit.ec50 / r2,
    # not statistic (the F-value) or effect_size (EC50). Use the REAL production
    # engine on canonical data, not the divergent P3 fixture that masked this.
    from ingest import ingest_file
    from stats.engine import analyze_ingest
    from narrative.templates import _stat_string

    _, stats = analyze_ingest(ingest_file(REPO / "data" / "unknown_a.txt"))
    assert stats.dose_fit is not None
    text = _stat_string(stats)
    assert f"EC50 = {stats.dose_fit.ec50:.3g}" in text
    assert f"R² = {stats.dose_fit.r2:.4f}" in text
    assert f"EC50 = {stats.statistic:.3g}" not in text


# =========================================================================== #
# Contract seam round-trip (Figure / Report / Bundle)
# =========================================================================== #
def test_contract_seam_round_trip(plate):
    d, s = plate
    fig, mf = R.render_groups(s, d, NATURE, caption="n = 3 subjects; mean ± SEM")
    fig.buffer_sha256 = buffer_hash(mf)
    rep = N.build_report(d, s, [fig])
    bundle = Bundle(archive="x", reproduce_py="r.py", requirements="req.txt",
                    figure_hashes={fig.id: fig.buffer_sha256})

    fig2 = from_dict(Figure, json.loads(to_json(fig)))
    assert fig2.id == fig.id and fig2.kind == "box"
    assert fig2.buffer_sha256 == fig.buffer_sha256
    assert fig2.spec["data"]["groups"][0]["label"] == "Vehicle"

    rep2 = from_dict(Report, json.loads(to_json(rep)))
    assert rep2.methods == rep.methods and rep2.captions == rep.captions

    b2 = from_dict(Bundle, json.loads(to_json(bundle)))
    assert b2.figure_hashes == bundle.figure_hashes


# =========================================================================== #
# Reproducibility bundle
# =========================================================================== #
def _bundle(tmp_path):
    sources, inputs = F.sources("demo")
    return run_figure(sources, NATURE, tmp_path / "out", hashes_for(inputs), REPO)


def test_bundle_artifacts(tmp_path):
    summary = _bundle(tmp_path)
    bdir = tmp_path / "out" / "bundle"
    for name in ("manifest.json", "reproduce.py", "requirements.txt", "decision_log.json"):
        assert (bdir / name).exists()
    assert (bdir / "_vendor" / "viz" / "renderers.py").exists()   # standalone
    assert summary["compliance_pass"] is True
    assert len(summary["figures"]) == 4


def test_requirements_pin_the_transitive_render_stack(tmp_path):
    _bundle(tmp_path)
    lines = (tmp_path / "out" / "bundle" / "requirements.txt").read_text().strip().splitlines()
    pinned = {line.split("==")[0] for line in lines}
    assert {"numpy", "scipy", "matplotlib", "pillow", "fonttools", "kiwisolver"} <= pinned
    assert all("==" in line for line in lines)


def test_manifest_records_every_dataset(tmp_path):
    # Regression (issue #14): multi-source manifests recorded only the first dataset.
    _bundle(tmp_path)
    m = json.loads((tmp_path / "out" / "bundle" / "manifest.json").read_text())
    assert [len(ds["figures"]) for ds in m["datasets"]] == [3, 1]
    assert m["datasets"][0]["figures"] == ["fig1_line", "fig2_box", "fig3_heatmap"]
    assert m["datasets"][0]["design"]["replication"]["n_bio"] == 6
    assert m["datasets"][1]["stats"]["dose_fit"]["ec50"] > 0
    assert m["datasets"][1]["figures"] == ["fig4_4pl"]
    assert all(f["buffer_sha256"] for f in m["figures"])
    assert m["input_hashes"] and m["decision_log"]


def test_reproduce_matches_buffer_hashes(tmp_path):
    _bundle(tmp_path)
    repro = tmp_path / "out" / "bundle" / "reproduce.py"
    proc = subprocess.run([sys.executable, str(repro)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REPRODUCED" in proc.stdout and proc.stdout.count("MATCH") == 4


def test_reproduce_fails_on_tampered_hash(tmp_path):
    _bundle(tmp_path)
    bdir = tmp_path / "out" / "bundle"
    m = json.loads((bdir / "manifest.json").read_text())
    m["figures"][0]["buffer_sha256"] = "0" * 64
    (bdir / "manifest.json").write_text(json.dumps(m))
    proc = subprocess.run([sys.executable, str(bdir / "reproduce.py")], capture_output=True, text=True)
    assert proc.returncode == 1 and "MISMATCH" in proc.stdout


# =========================================================================== #
# CLI acceptance
# =========================================================================== #
def _run_cli(args, cwd=REPO):
    return subprocess.run([sys.executable, "-m", "pipeline.cli", *args],
                          capture_output=True, text=True, cwd=cwd)


def _methods_line(stdout: str) -> str:
    return next(line for line in stdout.splitlines() if line.startswith("Data are "))


def test_cli_figure_demo_acceptance(tmp_path):
    out = tmp_path / "out"
    proc = _run_cli(["figure", "--fixture", "demo", "--template", "nature", "--out", str(out)])
    assert proc.returncode == 0, proc.stderr
    assert len(list((out / "figures").glob("*"))) == 16   # 4 figures x 4 formats
    assert (out / "compliance.json").exists()
    assert (out / "methods.txt").exists()
    checks = json.loads((out / "compliance.json").read_text())
    assert all(c["passed"] for c in checks)


@pytest.mark.parametrize("filename", ["plate_run_07.xlsx", "qpcr_ct.csv", "unknown_a.txt"])
def test_cli_instrument_vertical_slice(tmp_path, filename):
    # instrument -> P1 ingest_file -> P2 analyze_ingest -> P3 figure/paper/bundle
    out = tmp_path / "out"
    proc = _run_cli(["figure", str(REPO / "data" / filename),
                     "--template", "nature", "--out", str(out)])
    assert proc.returncode == 0, proc.stderr
    assert "compliance: PASS" in proc.stdout
    repro = subprocess.run([sys.executable, str(out / "bundle" / "reproduce.py")],
                           capture_output=True, text=True)
    assert repro.returncode == 0 and "REPRODUCED" in repro.stdout


def test_cli_fixture_and_instrument_report_the_same_numbers(tmp_path):
    # one honest number per file: --fixture is the production path, not a second engine
    a = _run_cli(["figure", "--fixture", "plate", "--out", str(tmp_path / "a")])
    b = _run_cli(["figure", str(REPO / "data" / "plate_run_07.xlsx"), "--out", str(tmp_path / "b")])
    assert a.returncode == 0 and b.returncode == 0
    assert _methods_line(a.stdout) == _methods_line(b.stdout)
    assert "p=0.202" in b.stdout and "p=0.00725" in b.stdout
    assert "p=0.271" not in b.stdout


def test_cli_json_input(tmp_path):
    proc = _run_cli(["figure", str(F.HERE / "stats_plate.json"), "--template", "acs",
                     "--out", str(tmp_path / "out")])
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "out" / "methods.txt").exists()


def test_cli_missing_input_exit_2(tmp_path):
    assert _run_cli(["figure", str(tmp_path / "nope.xlsx")]).returncode == 2


def test_cli_no_args_exit_2():
    assert _run_cli(["figure"]).returncode == 2


def test_cli_bad_instrument_exit_2(tmp_path):
    f = tmp_path / "data.xlsx"
    f.write_bytes(b"not a real xlsx")
    assert _run_cli(["figure", str(f)]).returncode == 2


def test_cli_no_signal_honest_error(tmp_path):
    f = tmp_path / "nosignal.csv"
    f.write_text("label\nalpha\nbeta\ngamma\n", encoding="utf-8")
    proc = _run_cli(["figure", str(f)])
    assert proc.returncode == 2
    assert "no signal" in proc.stderr
