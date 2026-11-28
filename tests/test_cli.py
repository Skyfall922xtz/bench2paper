"""CLI acceptance: figure subcommand produces the full deliverable."""

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _run(args, cwd):
    return subprocess.run([sys.executable, "-m", "pipeline.cli", *args],
                          capture_output=True, text=True, cwd=cwd)


def test_figure_demo_acceptance(tmp_path):
    proc = _run(["figure", "--fixture", "demo", "--template", "nature",
                 "--out", str(tmp_path / "out")], REPO)
    assert proc.returncode == 0, proc.stderr
    out = tmp_path / "out"
    figs = list((out / "figures").glob("*"))
    # 4 figures x 4 formats
    assert len(figs) == 16
    assert (out / "compliance.json").exists()
    assert (out / "methods.txt").exists()
    assert (out / "bundle" / "reproduce.py").exists()
    checks = json.loads((out / "compliance.json").read_text())
    assert all(c["passed"] for c in checks)


def test_figure_json_input(tmp_path):
    from tests.fixtures import stats_fixture as F
    proc = _run(["figure", str(F.HERE / "stats_plate.json"), "--template", "acs",
                 "--out", str(tmp_path / "out")], REPO)
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "out" / "methods.txt").exists()


def test_all_templates(tmp_path):
    for tpl in ("nature", "acs", "ieee"):
        proc = _run(["figure", "--fixture", "plate", "--template", tpl,
                     "--out", str(tmp_path / tpl)], REPO)
        assert proc.returncode == 0, (tpl, proc.stderr)


def test_missing_input_exit_2(tmp_path):
    proc = _run(["figure", str(tmp_path / "nope.xlsx")], REPO)
    assert proc.returncode == 2


def test_no_args_exit_2(tmp_path):
    proc = _run(["figure"], REPO)
    assert proc.returncode == 2


def test_instrument_file_honest_error(tmp_path):
    # P1/P2 not on this branch: must fail honestly, not guess
    f = tmp_path / "data.xlsx"
    f.write_bytes(b"not a real xlsx")
    proc = _run(["figure", str(f)], REPO)
    assert proc.returncode == 2
    assert "--fixture" in proc.stderr