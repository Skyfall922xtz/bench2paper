"""Reproducibility bundle: reproduce.py verifies pixel-buffer hashes."""

import json
import subprocess
import sys

from pipeline.figure import hashes_for, run_figure
from tests.fixtures import stats_fixture as F
from viz.themes import get_theme


def _bundle(tmp_path):
    sources = [F.build_plate(), F.build_dose()]
    inputs = [F.HERE / "stats_plate.json", F.HERE / "stats_dose.json"]
    repo_root = F.HERE.parent.parent
    return run_figure(sources, get_theme("nature"), tmp_path / "out",
                      hashes_for(inputs), repo_root)


def test_bundle_artifacts(tmp_path):
    summary = _bundle(tmp_path)
    bdir = tmp_path / "out" / "bundle"
    assert (bdir / "manifest.json").exists()
    assert (bdir / "reproduce.py").exists()
    assert (bdir / "requirements.txt").exists()
    assert (bdir / "decision_log.json").exists()
    assert summary["compliance_pass"] is True
    assert len(summary["figures"]) == 4


def test_requirements_pinned(tmp_path):
    _bundle(tmp_path)
    req = (tmp_path / "out" / "bundle" / "requirements.txt").read_text()
    for line in req.strip().splitlines():
        assert "==" in line  # every dependency pinned


def test_manifest_has_hashes_and_decisions(tmp_path):
    _bundle(tmp_path)
    m = json.loads((tmp_path / "out" / "bundle" / "manifest.json").read_text())
    assert m["input_hashes"]
    assert m["decision_log"]
    assert all(f["buffer_sha256"] for f in m["figures"])
    assert "versions" in m and m["versions"]["matplotlib"]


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
    m["figures"][0]["buffer_sha256"] = "0" * 64  # tamper
    (bdir / "manifest.json").write_text(json.dumps(m))
    proc = subprocess.run([sys.executable, str(bdir / "reproduce.py")],
                          capture_output=True, text=True)
    assert proc.returncode == 1
    assert "MISMATCH" in proc.stdout