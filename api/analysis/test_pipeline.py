"""Regression coverage for the built-in pipeline's replication and replay guarantees."""

import json
import subprocess
import sys
from dataclasses import asdict
from math import factorial
from pathlib import Path
from zipfile import ZipFile

import pytest

from contracts import STAGES
from demo.fixtures import ensure_fixtures

from . import run_pipeline
from .ingest import AnalysisError, read_input
from .study import compare, infer_design


def test_demo_plate_uses_samples_and_reproduces_pixels(tmp_path: Path) -> None:
    fixtures = ensure_fixtures(tmp_path / "inputs")
    artifacts = tmp_path / "artifacts"
    timeline = []
    result = run_pipeline(fixtures, {}, "nature", artifacts, lambda *event: timeline.append(event))
    assert [event[0] for event in timeline if event[1] == "complete"] == list(STAGES)

    plate, ct, dose = result.datasets
    assert [dataset.row_count for dataset in result.datasets] == [240, 16, 36]
    assert [len(dataset.preview) for dataset in result.datasets] == [20, 16, 20]
    assert plate.design.replication.paired and plate.design.replication.independent_n == 6
    assert plate.stats.alt is not None and plate.stats.alt.n == 240
    assert plate.stats.primary.p_value > 0.05 and plate.stats.alt.p_value < 0.005
    assert ct.stats.primary.n == 8 and ct.stats.alt is None
    assert dose.stats.primary.n == 12 and dose.stats.alt is None and dose.figure.spec["curve"]
    assert dose.stats.primary.p_value > 0
    assert plate.stats.alt.df % 1 != 0
    for dataset in result.datasets:
        assert set(dataset.figure.artifacts) == {"pdf", "png", "svg", "tiff"}
        assert all((artifacts / path).stat().st_size for path in dataset.figure.artifacts.values())
        assert all(check.passed for check in dataset.report.compliance)

    manifest = json.loads((artifacts / plate.bundle.manifest).read_text(encoding="utf-8"))
    assert manifest["decisions"] == [asdict(decision) for decision in result.decisions]
    extracted = tmp_path / "extracted"
    with ZipFile(artifacts / plate.bundle.archive) as bundle:
        bundle.extractall(extracted)
    completed = subprocess.run(
        [sys.executable, "reproduce.py"], cwd=extracted, capture_output=True, text=True, timeout=35, check=True,
    )
    assert "Verified SHA-256 for the input bytes and rendered pixels." in completed.stdout


def test_incomplete_pairs_fail_instead_of_switching_to_independent_samples(tmp_path: Path) -> None:
    path = tmp_path / "incomplete.csv"
    path.write_text(
        "Sample;Target;Ct;Condition\nA;signal;22,8;Before\nB;signal;23,1;Before\nA;signal;21,9;After\nC;signal;21,7;After\n",
        encoding="utf-8",
    )
    with pytest.raises(AnalysisError, match="exactly matched sample pairs"):
        run_pipeline([path], {}, "nature", tmp_path / "artifacts")


def test_perfect_dose_order_reports_exact_nonzero_probability(tmp_path: Path) -> None:
    path = tmp_path / "ordered.txt"
    path.write_text(
        "well conc_uM signal_au\nA1 1 0.06\nA2 2 0.14\nA3 4 0.36\nA4 8 0.72\n",
        encoding="utf-8",
    )
    ingested = read_input(path)
    stats, _ = compare(infer_design(ingested, {}), ingested.filename)
    assert stats.primary.statistic == 1.0
    assert stats.primary.p_value == 2 / factorial(4)
    assert "exact two-sided" in stats.notes[0]
