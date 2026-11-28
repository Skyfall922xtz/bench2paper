"""P3 figure engine test suite (canonical ``tests/test_viz.py``).

Covers themes, canonical-data fixtures, renderers, deterministic exports,
compliance, narrative, the reproducibility bundle, the CLI, and the contract
seam.  Asserts real behavior: pixel-hash determinism, compliance pass/fail,
pseudo-replication legibility, and reproduce.py verification.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.text import Text
from PIL import Image

from contracts import (
    Bundle,
    ComplianceCheck,
    Design,
    Figure,
    Report,
    Stats,
    from_dict,
    to_dict,
    to_json,
)
from narrative import templates as N
from pipeline.figure import hashes_for, run_figure
from qc import compliance as C
from tests.fixtures import stats_fixture as F
from viz import renderers as R
from viz.export import buffer_hash, export_figure, file_sha256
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
# Fixtures (derived from canonical data/)
# =========================================================================== #
def test_canonical_pseudoreplication_flip():
    d, s = F.build_plate()
    assert s.alt is not None and s.alt.p < 0.05
    assert s.comparisons[0].p_adj > 0.05


def test_plate_numbers_are_computed():
    d, s = F.build_plate()
    assert s.test == "two-way ANOVA"
    assert s.df == (1.0, 20.0)
    assert len(s.groups) == 2 and all(g.n == 3 for g in s.groups)
    assert len(s.timecourse) == 5
    assert len(s.plate) == 34
    assert s.n_used == 3
    assert {"sample", "standard", "blank"} <= {w.role for w in s.plate}


def test_plate_derives_from_canonical_data():
    d, s = F.build_plate()
    assert d.replication.n_bio == 3 and d.replication.n_tech == 4
    assert d.replication.subject_col == "Sample"
    assert d.test_family == "anova2"


def test_plate_build_is_byte_stable():
    a = to_dict(F.build_plate()[1])
    b = to_dict(F.build_plate()[1])
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_dose_fit_recovers_signal():
    d, s = F.build_dose()
    fit = s.dose_fit
    assert fit.r2 > 0.99
    assert 0.3 < fit.ec50 < 3.0
    lo, hi = fit.ec50_ci
    assert lo < fit.ec50 < hi
    assert len(fit.cov) == 4 and len(fit.cov[0]) == 4
    assert len(s.dose_points) == 12
    assert s.dose_unit == "μM"


def test_stats_json_round_trip():
    d, s = F.build_plate()
    d2 = from_dict(Design, to_dict(d))
    s2 = from_dict(Stats, to_dict(s))
    assert d2.replication.n_bio == 3
    assert s2.df == s.df and s2.n_used == 3
    assert s2.alt is not None and abs(s2.alt.p - s.alt.p) < 1e-12
    assert len(s2.timecourse) == 5


# =========================================================================== #
# Renderers
# =========================================================================== #
@pytest.fixture(scope="module")
def plate():
    return F.build_plate()


@pytest.fixture(scope="module")
def dose():
    return F.build_dose()


def test_format_p_exact():
    assert R.format_p(0.0001) == "p<0.001"
    assert R.format_p(0.001) == "p=0.001"
    assert R.format_p(0.05) == "p=0.05"
    assert R.format_p(0.12345) == "p=0.123"


@pytest.mark.parametrize("kind", ["line", "box", "heatmap"])
def test_plate_renderers_rerender_match(plate, kind):
    d, s = plate
    th = get_theme("nature")
    fig, mf = R.RENDERERS[kind](s, d, th, caption=N.figure_caption(kind, d, s, 1))
    h1 = buffer_hash(mf)
    _, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == h1
    assert fig.spec["kind"] == kind
    assert fig.width_mm == pytest.approx(89.0, abs=0.5)


def test_dose_renderer_rerender_match(dose):
    d, s = dose
    fig, mf = R.render_dose(s, d, get_theme("nature"), caption=N.figure_caption("4pl", d, s, 4))
    _, mf2 = R.rerender_from_spec(fig.spec)
    assert buffer_hash(mf2) == buffer_hash(mf)


def test_4pl_cov_roundtrip_band_invariant(dose):
    # Issue #7 (P3 payload): contracts JSON round-trip loosens cov inner tuples to
    # lists; the rendered delta-method CI band must be pixel-identical either way.
    d, s = dose
    th = get_theme("nature")
    _, mf_tuples = R.render_dose(s, d, th, caption="x")
    s_round = from_dict(Stats, json.loads(to_json(s)))  # cov inner tuples -> lists
    _, mf_lists = R.render_dose(s_round, d, th, caption="x")
    assert buffer_hash(mf_tuples) == buffer_hash(mf_lists)


def test_4pl_delta_band_matches_numerical_reference(dose):
    # Validate the analytic delta-method gradient against an independent
    # finite-difference reference (not the engine's own output).
    d, s = dose
    fit = s.dose_fit
    cov = np.asarray(fit.cov, dtype=float)
    params = [fit.bottom, fit.top, fit.ec50, fit.hill]
    for x in (0.1, 1.0, 10.0):
        g = R._fourpl_grad(np.array([x]), *params)[0]
        var_analytic = float(g @ cov @ g)
        eps = 1e-6
        num = []
        for i in range(4):
            pp, pm = list(params), list(params)
            pp[i] += eps
            pm[i] -= eps
            num.append((R._fourpl(np.array([x]), *pp)[0]
                        - R._fourpl(np.array([x]), *pm)[0]) / (2 * eps))
        var_num = float(np.array(num) @ cov @ np.array(num))
        assert abs(var_analytic - var_num) < 1e-5 * max(1.0, var_num)


def test_two_renders_identical_pixel_hash(plate):
    d, s = plate
    th = get_theme("nature")
    h1 = buffer_hash(R.render_timecourse(s, d, th, caption="x")[1])
    h2 = buffer_hash(R.render_timecourse(s, d, th, caption="x")[1])
    assert h1 == h2


def test_spec_is_rich_enough(plate):
    d, s = plate
    fig, _ = R.render_groups(s, d, get_theme("nature"), caption="x")
    for key in ("kind", "template", "data", "labels", "units", "n",
                "replicate_type", "error", "palette", "fonts", "lines"):
        assert key in fig.spec
    assert fig.spec["n"] == 3


def test_significance_bracket_present(plate):
    d, s = plate
    _, mf = R.render_groups(s, d, get_theme("nature"), caption="x")
    texts = [t.get_text() for t in mf.findobj(match=Text)]
    assert any(t.startswith("p=") or t.startswith("p<") for t in texts)


def test_pseudoreplication_legible(plate):
    d, s = plate
    _, mf = R.render_groups(s, d, get_theme("nature"), caption="x")
    texts = " ".join(t.get_text() for t in mf.findobj(match=Text))
    assert "naive" in texts and "honest" in texts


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
    th = get_theme("nature")
    seq = buffer_hash(R.render_timecourse(s, d, th, caption="x")[1])
    with ThreadPoolExecutor(max_workers=4) as ex:
        hashes = list(ex.map(lambda _: buffer_hash(R.render_timecourse(s, d, th, caption="x")[1]), range(8)))
    assert all(h == seq for h in hashes)


# =========================================================================== #
# Exports
# =========================================================================== #
def _export_fig():
    d, s = F.build_plate()
    return R.render_timecourse(s, d, get_theme("nature"),
                               caption="Data are mean ± SEM (n = 3 biological replicates).")


def test_all_four_formats(tmp_path):
    fig, mf = _export_fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    assert set(paths) == {"png", "svg", "pdf", "tiff"}
    for p in paths.values():
        assert file_sha256(p)


def test_tiff_is_lzw(tmp_path):
    fig, mf = _export_fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    with Image.open(paths["tiff"]) as im:
        assert im.info.get("compression") == "tiff_lzw"


def test_png_date_stripped_and_600dpi(tmp_path):
    fig, mf = _export_fig()
    paths = export_figure(mf, tmp_path, fig.id, get_theme("nature"))
    with Image.open(paths["png"]) as im:
        assert "Date" not in im.info and "Creation Time" not in im.info
        assert round(im.info.get("dpi", (0, 0))[0]) == 600


def test_svg_export_determinism(tmp_path):
    fig, mf = _export_fig()
    a = export_figure(mf, tmp_path / "a", fig.id, get_theme("nature"))
    b = export_figure(mf, tmp_path / "b", fig.id, get_theme("nature"))
    assert file_sha256(a["svg"]) == file_sha256(b["svg"])


# =========================================================================== #
# Compliance
# =========================================================================== #
def _render(kind, stats, design, template="nature"):
    th = get_theme(template)
    return R.RENDERERS[kind](stats, design, th, caption=N.figure_caption(kind, design, stats, 1))


def _rules(results):
    return {rule: passed for rule, passed, _ in results}


@pytest.mark.parametrize("kind", ["line", "box", "heatmap"])
def test_good_figures_pass(kind):
    d, s = F.build_plate()
    fig, mf = _render(kind, s, d)
    res = C.check_figure(mf, fig, get_theme("nature"))
    assert C.all_passed(res), [r for r in res if not r[1]]


def test_dose_passes():
    d, s = F.build_dose()
    fig, mf = _render("4pl", s, d)
    assert C.all_passed(C.check_figure(mf, fig, get_theme("nature")))


def test_min_font_failure():
    d, s = F.build_plate()
    fig, mf = _render("line", s, d)
    mf.axes[0].text(0.5, 0.5, "tiny", fontsize=2.0)
    assert _rules(C.check_figure(mf, fig, get_theme("nature")))["min_font_pt"] is False


def test_axis_units_failure():
    d, s = F.build_plate()
    fig, mf = _render("line", s, d)
    mf.axes[0].set_ylabel("")
    assert _rules(C.check_figure(mf, fig, get_theme("nature")))["axis_units"] is False


def test_n_and_replicate_failure():
    d, s = F.build_plate()
    th = get_theme("nature")
    fig, mf = R.render_timecourse(s, d, th, caption="No sample size here.")
    assert _rules(C.check_figure(mf, fig, th))["n_and_replicate"] is False


def test_error_bars_failure_when_caption_silent():
    d, s = F.build_plate()
    th = get_theme("nature")
    fig, mf = R.render_timecourse(s, d, th, caption="n = 3 biological replicates.")
    assert _rules(C.check_figure(mf, fig, th))["error_bars"] is False


def test_colorblind_simulation_okabe_ito():
    colors = list(get_theme("nature").palette[:4])
    for name, dist, pair in C.simulate_cvd(colors):
        assert dist >= C._CVD_MIN_DISTANCE, (name, dist, pair)


def test_colorblind_reduces_separation():
    colors = ["#FF0000", "#00FF00"]
    normal = float(np.linalg.norm(C._hex_to_rgb01(colors[0]) - C._hex_to_rgb01(colors[1])))
    deutan = next(d for n, d, _ in C.simulate_cvd(colors) if n == "deuteranopia")
    assert deutan < normal


def test_compliance_jsonable():
    d, s = F.build_plate()
    fig, mf = _render("box", s, d)
    js = C.to_jsonable(C.check_figure(mf, fig, get_theme("nature")))
    assert all(set(r) == {"rule", "passed", "detail"} for r in js)


# =========================================================================== #
# Narrative
# =========================================================================== #
def test_methods_has_required_facts():
    d, s = F.build_plate()
    m = N.methods_paragraph(d, s)
    assert "n = 3" in m and "biological" in m and "SEM" in m
    assert "two-way ANOVA" in m and "Tukey" in m and "F(1,20)" in m


def test_methods_pseudoreplication_uses_honest_endpoint():
    d, s = F.build_plate()
    m = N.methods_paragraph(d, s)
    assert "p=0.271" in m and "pseudo-replication" in m


def test_methods_deterministic():
    d, s = F.build_plate()
    assert N.methods_paragraph(d, s) == N.methods_paragraph(d, s)


def test_captions_state_n_and_error():
    d, s = F.build_plate()
    for kind in ("line", "box", "heatmap"):
        assert "n =" in N.figure_caption(kind, d, s, 1)
    assert "SEM" in N.figure_caption("line", d, s, 1)
    assert "IQR" in N.figure_caption("box", d, s, 2)


def test_dose_caption_has_ec50_ci():
    d, s = F.build_dose()
    cap = N.figure_caption("4pl", d, s, 4)
    assert "EC50" in cap and "95% CI" in cap and "R²" in cap


# =========================================================================== #
# Contract seam round-trip (Figure / Report / Bundle)
# =========================================================================== #
def test_contract_seam_round_trip():
    d, s = F.build_plate()
    fig, mf = R.render_groups(s, d, get_theme("nature"),
                              caption="n = 3 biological replicates; SEM")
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
    sources = [F.build_plate(), F.build_dose()]
    inputs = [F.HERE / "stats_plate.json", F.HERE / "stats_dose.json"]
    return run_figure(sources, get_theme("nature"), tmp_path / "out", hashes_for(inputs), REPO)


def test_bundle_artifacts(tmp_path):
    summary = _bundle(tmp_path)
    bdir = tmp_path / "out" / "bundle"
    for name in ("manifest.json", "reproduce.py", "requirements.txt", "decision_log.json"):
        assert (bdir / name).exists()
    assert summary["compliance_pass"] is True
    assert len(summary["figures"]) == 4


def test_requirements_pinned(tmp_path):
    _bundle(tmp_path)
    req = (tmp_path / "out" / "bundle" / "requirements.txt").read_text()
    for line in req.strip().splitlines():
        assert "==" in line


def test_manifest_has_hashes_and_decisions(tmp_path):
    _bundle(tmp_path)
    m = json.loads((tmp_path / "out" / "bundle" / "manifest.json").read_text())
    assert m["input_hashes"] and m["decision_log"]
    assert all(f["buffer_sha256"] for f in m["figures"])
    assert m["versions"]["matplotlib"]


def test_reproduce_matches_buffer_hashes(tmp_path):
    _bundle(tmp_path)
    repro = tmp_path / "out" / "bundle" / "reproduce.py"
    proc = subprocess.run([sys.executable, str(repro)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REPRODUCED" in proc.stdout
    assert proc.stdout.count("MATCH") == 4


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
def _run_cli(args, cwd):
    return subprocess.run([sys.executable, "-m", "pipeline.cli", *args],
                          capture_output=True, text=True, cwd=cwd)


def test_cli_figure_demo_acceptance(tmp_path):
    proc = _run_cli(["figure", "--fixture", "demo", "--template", "nature",
                     "--out", str(tmp_path / "out")], REPO)
    assert proc.returncode == 0, proc.stderr
    out = tmp_path / "out"
    assert len(list((out / "figures").glob("*"))) == 16  # 4 figures x 4 formats
    assert (out / "compliance.json").exists()
    assert (out / "methods.txt").exists()
    assert (out / "bundle" / "reproduce.py").exists()
    assert all(c["passed"] for c in json.loads((out / "compliance.json").read_text()))


def test_cli_figure_json_input(tmp_path):
    proc = _run_cli(["figure", str(F.HERE / "stats_plate.json"), "--template", "acs",
                     "--out", str(tmp_path / "out")], REPO)
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "out" / "methods.txt").exists()


def test_cli_missing_input_exit_2(tmp_path):
    assert _run_cli(["figure", str(tmp_path / "nope.xlsx")], REPO).returncode == 2


def test_cli_no_args_exit_2(tmp_path):
    assert _run_cli(["figure"], REPO).returncode == 2


def test_cli_instrument_honest_error(tmp_path):
    f = tmp_path / "data.xlsx"
    f.write_bytes(b"not a real xlsx")
    proc = _run_cli(["figure", str(f)], REPO)
    assert proc.returncode == 2  # ingest fails loudly, no guessing


@pytest.mark.parametrize("filename", ["plate_run_07.xlsx", "qpcr_ct.csv", "unknown_a.txt"])
def test_cli_instrument_vertical_slice(tmp_path, filename):
    # instrument -> P1 ingest_file -> P2 analyze_ingest -> P3 figure/paper/bundle
    out = tmp_path / "out"
    proc = _run_cli(["figure", str(REPO / "data" / filename),
                     "--template", "nature", "--out", str(out)], REPO)
    assert proc.returncode == 0, proc.stderr
    assert "compliance: PASS" in proc.stdout
    assert (out / "methods.txt").exists()
    repro = subprocess.run([sys.executable, str(out / "bundle" / "reproduce.py")],
                           capture_output=True, text=True)
    assert repro.returncode == 0 and "REPRODUCED" in repro.stdout


def test_cli_plate_pseudoreplication_flip(tmp_path):
    proc = _run_cli(["figure", str(REPO / "data" / "plate_run_07.xlsx"),
                     "--template", "nature", "--out", str(tmp_path / "out")], REPO)
    assert proc.returncode == 0, proc.stderr
    # honest mixed-model p~0.202 (ns) vs naive well-level p~0.0072 (sig)
    assert "p=0.202" in proc.stdout and "p=0.00725" in proc.stdout


def test_cli_no_signal_honest_error(tmp_path):
    f = tmp_path / "nosignal.csv"
    f.write_text("label\nalpha\nbeta\ngamma\n", encoding="utf-8")
    proc = _run_cli(["figure", str(f)], REPO)
    assert proc.returncode == 2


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