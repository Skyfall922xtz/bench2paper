"""Tests for the P4/P3 publication handoff."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from contracts import Bundle, ComplianceCheck, Decision, Design, Figure, GroupSummary, Replication, Report, Stats
from pipeline import publication
from pipeline.publication import P3Stages, PublicationUnavailable

_DIGEST = "b" * 64
_INPUTS = {"plate.xlsx": "a" * 64}


@pytest.fixture
def seam(monkeypatch):
    design = Design(
        {"Arm": ["Vehicle", "Drug"]}, "signal", "AU", None, None, False, "sample", None,
        Replication("biological", "sample", None, 4, 0), "t2",
    )
    stats = Stats(
        test="Welch", statistic=0.2, df=(2.0,), p=0.8, p_adj=None, correction=None,
        effect_name="Cohen's d", effect_size=0.1, ci=(-1.0, 1.0), assumptions={}, n_used=4,
        groups=[GroupSummary("Vehicle", 2, 0.3, 0.1, 0.15), GroupSummary("Drug", 2, 0.4, 0.2, 0.3)],
    )
    decision = Decision("bundle", "Archived analysis", "P3 supplied canonical pixels.", 1.0)
    calls = []

    def clear():
        calls.append("clear")

    handle = SimpleNamespace(clear=clear)

    def render(actual_stats, actual_design, theme, *, figure_id, caption):
        assert (actual_stats, actual_design, theme) == (stats, design, "nature")
        calls.append("render")
        return Figure(figure_id, "box", "nature", 89, 64, 600, caption, {"kind": "box"}), handle

    def check(rendered, figure, theme):
        assert (rendered, theme) == (handle, "nature")
        calls.append("compliance")
        return [("Check", True, "Actual figure checked")]

    def report(*args):
        return Report("Methods", "Results", ["Caption"])

    modules = {
        "viz.themes": SimpleNamespace(get_theme=lambda template: template),
        "viz.renderers": SimpleNamespace(RENDERERS={"box": render}),
        "qc.compliance": SimpleNamespace(check_figure=check),
        "narrative.templates": SimpleNamespace(figure_caption=lambda *args: "Caption", build_report=report),
        "prov.bundle": SimpleNamespace(),
    }
    monkeypatch.setattr(publication, "_module", modules.__getitem__)
    return design, stats, decision, calls, modules


def _receipt(out_dir, figures, input_hashes, decisions):
    hashes = {}
    for figure, _ in figures:
        figure.buffer_sha256 = _DIGEST
        hashes[figure.id] = _DIGEST
        figure.files = {}
        for extension in ("png", "svg", "pdf", "tiff"):
            relative = f"figures/{figure.id}.{extension}"
            path = out_dir / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(extension, encoding="utf-8")
            # Exercise both absolute and P3-output-relative declarations.
            figure.files[extension] = str(path) if extension == "png" else relative
    return Bundle("", "reproduce.py", "requirements.txt", input_hashes, decisions, hashes, {"schema": 1})


def test_p3_bundle_is_the_only_figure_export_and_publishes_relative_paths(seam, tmp_path: Path) -> None:
    design, stats, decision, calls, modules = seam
    output = tmp_path / "dataset-01"

    def build(out_dir, figures, actual_design, actual_stats, report, checks, inputs, decisions, theme, repo_root):
        calls.append("bundle")
        assert out_dir == output / "p3"
        assert actual_design is design and actual_stats is stats
        assert report.captions == ["Caption"]
        assert checks == [("dataset-01-figure-01 · Check", True, "Actual figure checked")]
        assert inputs == _INPUTS and decisions == [decision]
        assert theme == "nature" and (repo_root / "contracts.py").is_file()
        return _receipt(out_dir, figures, inputs, decisions)

    modules["prov.bundle"].build_bundle = build
    stages = P3Stages()
    result = stages.render(stats, design, "nature", output, "dataset-01")
    assert calls == ["render", "compliance"]
    assert result.compliance == [ComplianceCheck("dataset-01-figure-01 · Check", True, "Actual figure checked")]
    assert not list(output.iterdir())
    report = stages.write_report(design, stats, result)
    receipt = stages.build_bundle(design, stats, result, report, _INPUTS, [decision], "nature", output, "dataset-01")
    assert calls == ["render", "compliance", "bundle", "clear"]
    assert result.rendered == []
    figure = result.figures[0]
    assert figure.kind == figure.spec["kind"] == "box"
    assert figure.buffer_sha256 == receipt.figure_hashes[figure.id] == _DIGEST
    assert set(figure.files) == {"png", "svg", "pdf", "tiff"}
    assert all(path.startswith("dataset-01/p3/figures/") and (tmp_path / path).is_file() for path in figure.files.values())


@pytest.mark.parametrize("problem", ["pixel checksum conflicts", "artifact inside", "canonical contracts"])
def test_p3_bundle_rejects_invalid_receipts_and_keeps_artifacts_private(seam, tmp_path: Path, problem: str) -> None:
    design, stats, decision, calls, modules = seam
    output = tmp_path / "dataset-01"
    unrelated = tmp_path / "unrelated.png"
    unrelated.write_text("not a job artifact", encoding="utf-8")

    def build(out_dir, figures, design, stats, report, checks, inputs, decisions, theme, repo_root):
        if problem == "canonical contracts":
            raise TypeError("Bundle.__init__() got an unexpected keyword argument 'dir'")
        receipt = _receipt(out_dir, figures, inputs, decisions)
        figure, _ = figures[0]
        if problem == "artifact inside":
            figure.files["png"] = str(unrelated)
        else:
            figure.buffer_sha256 = "c" * 64
        return receipt

    modules["prov.bundle"].build_bundle = build
    stages = P3Stages()
    result = stages.render(stats, design, "nature", output, "dataset-01")
    report = stages.write_report(design, stats, result)
    with pytest.raises(PublicationUnavailable, match=problem):
        stages.build_bundle(design, stats, result, report, _INPUTS, [decision], "nature", output, "dataset-01")
    assert not result.figures[0].files and not result.figures[0].buffer_sha256
    assert calls[-1] == "clear"


def test_missing_provenance_package_has_actionable_error(monkeypatch):
    def import_missing(name):
        raise ModuleNotFoundError(name="prov")

    monkeypatch.setattr(publication, "import_module", import_missing)
    with pytest.raises(PublicationUnavailable, match=r"canonical P3 package \(prov\.bundle\)"):
        publication._module("prov.bundle")


@pytest.mark.parametrize(("figure_kind", "spec_kind"), [("line", "box"), ("box", "groups")])
def test_renderer_kind_must_match_the_render_spec(seam, tmp_path, figure_kind, spec_kind):
    design, stats, _, _, modules = seam
    render = modules["viz.renderers"].RENDERERS["box"]

    def mismatched(*args, **kwargs):
        figure, rendered = render(*args, **kwargs)
        figure.kind = figure_kind
        figure.spec["kind"] = spec_kind
        return figure, rendered

    modules["viz.renderers"].RENDERERS["box"] = mismatched
    with pytest.raises(PublicationUnavailable, match="both the Figure and its render spec"):
        P3Stages().render(stats, design, "nature", tmp_path, "dataset-01")


@pytest.mark.parametrize("checks", [[], [("axis", "passed", "invalid flag")], [("axis", True)]])
def test_p3_rejects_missing_or_invalid_compliance_rows(seam, tmp_path, checks):
    design, stats, _, _, modules = seam
    modules["qc.compliance"].check_figure = lambda *_: checks
    with pytest.raises(PublicationUnavailable, match="figure compliance checks"):
        P3Stages().render(stats, design, "nature", tmp_path, "dataset-01")
