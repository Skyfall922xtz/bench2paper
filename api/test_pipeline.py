"""Exercise the production composition with real P1 and canonical stage doubles."""

from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from contracts import (
    Bundle, ComplianceCheck, Decision, Design, Figure, JobResult, Replication, Report, Stats, from_dict, to_dict,
)
from demo.fixtures import DATA_DIR, DEMO_NAMES, ensure_fixtures
from pipeline import run
from pipeline.adapter_inputs import ARCHIVED_RECIPE, COMPANION, EXAMPLE, HOLDOUT
from pipeline.p2_boundary import P2Stages, P2Unavailable
from pipeline.publication import Publication

from .main import Settings, create_app


def test_canonical_demo_fixtures_and_tier_three_adapter(tmp_path, monkeypatch):
    generated = ensure_fixtures(tmp_path)
    assert [path.name for path in generated] == list(DEMO_NAMES)
    assert all(path.read_bytes() == (DATA_DIR / path.name).read_bytes() for path in generated)

    plate, ct, unknown = [run._read_source(path) for path in generated]
    assert plate.adapter_id == "plate_softmax_v1"
    assert {"STANDARD", "BLANK"}.issubset({str(row["Arm"]).upper() for row in plate.records})
    assert ct.adapter_id == "qpcr_csv_v1"
    assert len({row["Target"] for row in ct.records}) == 2
    assert unknown.adapter_id.startswith("synth_")
    assert unknown.row_count == 36
    assert unknown.adapter_validation and "header_row:" in unknown.adapter_validation.yaml
    assert unknown.adapter_validation.checks and all(check.passed for check in unknown.adapter_validation.checks)
    assert any("validated" in entry.why for entry in unknown.decisions)
    assert all(Path(dataset.path).name == dataset.path for dataset in (plate, ct, unknown))

    root = tmp_path / "archive"
    source = root / "input" / EXAMPLE
    source.parent.mkdir(parents=True)
    source.write_bytes((DATA_DIR / EXAMPLE).read_bytes())
    (root / COMPANION).parent.mkdir()
    for relative in (COMPANION, HOLDOUT):
        (root / relative).write_bytes((DATA_DIR / relative.name).read_bytes())
    (root / ARCHIVED_RECIPE).write_text(unknown.adapter_validation.yaml, encoding="utf-8")
    monkeypatch.setattr(run, "_ROOT", root)
    archived = run._read_source(source)
    assert archived.adapter_validation is not None
    assert archived.adapter_validation.proposal_source == "archive"
    assert archived.adapter_validation.checks == unknown.adapter_validation.checks
    assert archived.records == unknown.records

    (root / HOLDOUT).write_bytes(b"unrecognizable holdout\n")
    with pytest.raises(ValueError, match=r"archived adapter failed held-out validation.*row_count \[fail\].*holdout parse failed"):
        run._read_source(source)


def test_canonical_ct_targets_are_sent_to_p2_as_separate_paired_assays():
    source = run._read_source(DATA_DIR / "qpcr_ct.csv")
    stages = P2Stages()
    engine = stages.combined()
    if engine is None:
        pytest.skip("P2 engine has not landed in this checkout")
    targets = sorted({row["Target"] for row in source.records})
    design, stats = run._run_p2(stages, engine, source, {"target": targets[-1]})
    assert design.pairing and design.replication.n_bio == 8
    assert f"Target {targets[0]}" in stats.effects
    assert targets[-1] in design.decisions[-1].what



def test_missing_p2_fails_at_design_after_real_ingest(tmp_path, monkeypatch):
    monkeypatch.setenv("BENCH2PAPER_P2_DESIGN", "_absent_p2_design:infer_design")
    trace = []
    with pytest.raises(P2Unavailable, match="implementation is absent"):
        run.run_pipeline([DATA_DIR / "unknown_a.txt"], {}, "nature", tmp_path, lambda *event: trace.append(event))
    assert [event[0] for event in trace if event[1] == "complete"] == ["ingest", "schema"]
    assert trace[-1][:2] == ("design", "running")
    assert any(event[0] == "schema" and event[1] == "running" and "Held-out" in event[2] for event in trace)
    assert not list(tmp_path.iterdir())


def test_production_runner_completes_transport_with_canonical_stage_boundaries(tmp_path, monkeypatch):
    seen = []

    def infer(self, ingested, config):
        seen.append(("design", ingested.path, config["test_option"]))
        return Design(
            {"Arm": ["Vehicle", "Drug"]}, "Abs 450", None, "Time [h]", None, False,
            "Sample", None, Replication("biological", "Sample", "Well", 6, 24), "mixedlm",
            [Decision("design", "model inputs validated", "canonical test double")],
        )

    def analyze(self, ingested, design, config):
        seen.append(("stats", ingested.path, config["test_option"]))
        assert design.subject_col == "Sample"
        return Stats("test double", 1, (), 0.4, None, None, "", None, None, {}, 6)

    def render(self, stats, design, template, output, relative):
        assert stats.n_used == 6 and design.test_family == "mixedlm"
        output.mkdir(parents=True)
        files = {}
        for extension in ("png", "svg", "pdf", "tiff"):
            filename = f"test.{extension}"
            (output / filename).write_bytes(b"canonical test artifact")
            files[extension] = f"{relative}/{filename}"
        figure = Figure("test", "line", template, 89, 60, 600, "caption", {"test_spec": True}, files, "a" * 64)
        return Publication([figure], [ComplianceCheck("test", True, "boundary verified")])

    def write_report(self, design, stats, publication):
        return Report("methods", "results", ["caption"], publication.compliance)

    def build_bundle(self, design, stats, publication, report, input_hashes, decisions, template, output, segment):
        assert decisions[-1].stage == "bundle"
        return Bundle("", "", "", input_hashes=input_hashes, figure_hashes={"test": "a" * 64})

    monkeypatch.setattr(P2Stages, "combined", lambda self: None)
    monkeypatch.setattr(P2Stages, "infer", infer)
    monkeypatch.setattr(P2Stages, "analyze", analyze)
    monkeypatch.setattr(run.P3Stages, "render", render)
    monkeypatch.setattr(run.P3Stages, "write_report", write_report)
    monkeypatch.setattr(run.P3Stages, "build_bundle", build_bundle, raising=False)
    settings = Settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        inputs = [("files", (name, (DATA_DIR / name).read_bytes())) for name in DEMO_NAMES]

        def submit():
            response = client.post("/jobs", files=inputs, data={"config": '{"test_option":2}'})
            assert response.status_code == 202
            job_id = response.json()["job_id"]
            assert "event: done" in client.get(f"/jobs/{job_id}/events").text
            snapshot = client.get(f"/jobs/{job_id}").json()
            assert snapshot["status"] == "complete", snapshot.get("error")
            return snapshot

        live = submit()
        replay = submit()
        assert replay["source"] == "cache" and live["result"] == replay["result"]
        assert len(seen) == 6 and all(item[2] == 2 for item in seen)
        assert [event["stage"] for event in live["events"] if event["status"] == "complete"] == [
            "ingest", "schema", "design", "stats", "figure", "paper", "bundle",
        ]
        round_trip = from_dict(JobResult, live["result"])
        assert to_dict(round_trip) == live["result"]
        dataset = live["result"]["datasets"][0]
        prefix = f"/artifacts/{live['job_id']}/"
        archive_response = client.get(prefix + dataset["bundle"]["archive"])
        assert archive_response.status_code == 200
        manifest = client.get(prefix + dataset["bundle"]["manifest_path"]).json()
        assert manifest["stats"]["n_used"] == 6
        assert manifest["publication_pixel_hashes"] == {"test": "a" * 64}
        document = tmp_path / "test.zip"
        document.write_bytes(archive_response.content)
        with ZipFile(document) as archive:
            assert archive.testzip() is None
            assert {"contracts.py", "pipeline/run.py", "reproduce.py", "manifest.json", "requirements.txt"}.issubset(archive.namelist())


def test_ambiguous_generic_column_reports_a_structured_clarification(tmp_path):
    source = b"Sample,Pattern description\nA,one\nB,two\nC,three\nD,four\n"
    with TestClient(create_app(Settings(tmp_path))) as client:
        submitted = client.post("/jobs", files={"files": ("behavior_dataset.csv", source)})
        assert submitted.status_code == 202
        job_url = f"/jobs/{submitted.json()['job_id']}"
        assert "event: done" in client.get(f"{job_url}/events").text
        snapshot = client.get(job_url).json()

    assert snapshot["status"] == "failed"
    assert snapshot["result"] is None
    assert snapshot["issue"] == {
        "kind": "schema_clarification",
        "file": "behavior_dataset.csv",
        "column": "Pattern description",
    }
    assert snapshot["events"][-1]["stage"] == "schema"
    assert "confirm role/unit" in snapshot["error"]
    assert all(event["stage"] not in ("design", "stats") for event in snapshot["events"])
