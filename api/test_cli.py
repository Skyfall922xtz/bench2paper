"""Regression checks for the command line's canonical analysis paths."""

import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from ingest.errors import SynthesisError
from pipeline.cli import main

_ROOT = Path(__file__).resolve().parents[1]
_DATA = _ROOT / "data"


def _run(tmp_path, *arguments):
    environment = {**os.environ, "PYTHONPATH": str(_ROOT), "PYTHONIOENCODING": "cp1252"}
    for variable in ("OPENAI_API_KEY", "B2P_LLM_API_KEY", "BENCH2PAPER_ENABLE_SYNTH_LLM"):
        environment.pop(variable, None)
    return subprocess.run(
        [sys.executable, "-m", "pipeline.cli", *map(str, arguments)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        timeout=120,
    )


def test_synth_json_is_ascii_safe_and_retains_unicode(tmp_path):
    completed = _run(
        tmp_path, "synth", _DATA / "unknown_a.txt", _DATA / "unknown_b.txt",
        "--holdout", _DATA / "unknown_holdout.txt",
    )
    assert completed.returncode == 0, completed.stderr.decode("cp1252")
    output = completed.stdout.decode("ascii")
    result = json.loads(output)
    assert result["validation"]["passed"]
    assert result["spec"]["columns"]["conc_uM"]["unit"] == "μM"


def test_synth_failure_has_its_documented_exit_code(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise SynthesisError("Held-out validation failed.")

    monkeypatch.setattr("ingest.synthesizer.synthesize_adapter", fail)
    assert main(["synth", "a.txt", "b.txt", "--holdout", "c.txt"]) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[synthesis-error] Held-out validation failed." in captured.err


def test_stats_cli_runs_canonical_design_and_statistics(tmp_path):
    completed = _run(tmp_path, "stats", _DATA / "qpcr_ct.csv", "--preview", 2)
    assert completed.returncode == 0, completed.stderr.decode("cp1252")
    payload = json.loads(completed.stdout)
    assert payload["row_count"] == 32 and len(payload["preview_rows"]) == 2
    assert payload["design"]["pairing"]
    assert payload["stats"]["n_used"] == 8
    assert 0 <= payload["stats"]["p"] <= 1
    assert any(key.startswith("Target ") for key in payload["stats"]["effects"])


def test_raw_figure_cli_publishes_outer_bundle_and_receipt(tmp_path):
    source = _DATA / "unknown_a.txt"
    output = tmp_path / "figure output"
    completed = _run(tmp_path, "figure", source, "--out", output)
    assert completed.returncode == 0, completed.stderr.decode("cp1252")
    assert "compliance: PASS" in completed.stdout.decode("cp1252")

    archive_path = output / "dataset-01" / "reproducibility.zip"
    manifest = json.loads((output / "bundle" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["input"]["name"] == source.name
    assert manifest["stats"]["dose_fit"]["ec50"] > 0
    checks = manifest["adapter_validation"]["checks"]
    assert checks and all(check["passed"] for check in checks)
    assert (output / "methods.txt").read_text(encoding="utf-8").strip() == manifest["report"]["methods"]
    assert {artifact.suffix for artifact in (output / "figures").iterdir()} == {".png", ".svg", ".pdf", ".tiff"}
    with ZipFile(archive_path) as bundle:
        assert bundle.read(f"input/{source.name}") == source.read_bytes()
        assert bundle.read("validated-adapter.yaml").decode("utf-8") == manifest["adapter_validation"]["yaml"]
        assert json.loads(bundle.read("manifest.json")) == manifest
        assert (output / "bundle" / "reproduce.py").read_bytes() == bundle.read("reproduce.py")


@pytest.mark.parametrize("filename", ["missing.xlsx", "invalid.json"])
def test_figure_invalid_inputs_exit_without_traceback(tmp_path, filename):
    path = tmp_path / filename
    if path.suffix == ".json":
        path.write_text('{"design": {}}', encoding="utf-8")
    completed = _run(tmp_path, "figure", path)
    assert completed.returncode == 2
    assert b"[figure-error]" in completed.stderr and b"Traceback" not in completed.stderr



@pytest.mark.parametrize("raw_json", [[{"reading": 2}], {"records": [{"reading": 2}]}])
def test_figure_dispatches_raw_json_to_production_runner(tmp_path, monkeypatch, raw_json):
    path = tmp_path / "instrument.json"
    path.write_text(json.dumps(raw_json), encoding="utf-8")
    output = tmp_path / "out"
    calls = []

    def capture(source, template, directory):
        calls.append((source, template, directory))
        return {}

    monkeypatch.setattr("pipeline.cli._figure_from_input", capture)
    monkeypatch.setattr("pipeline.cli._print_figure_summary", lambda *_: 0)
    assert main(["figure", str(path), "--template", "ieee", "--out", str(output)]) == 0
    assert calls == [(path, "ieee", output)]
