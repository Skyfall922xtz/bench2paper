"""Transport and cache regressions using a small deterministic test runner."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from contracts import (
    Bundle, Column, ComplianceCheck, DatasetResult, Decision,
    Design, Figure, JobResult, Replication, Report, STAGES, Stats,
)

from demo.fixtures import DEMO_NAMES, ensure_fixtures

from .main import Settings, create_app


def run_test_pipeline(inputs, config, template, output_dir, emit):
    assert inputs[0].read_bytes()
    for stage in STAGES:
        emit(stage, "running", f"Start {stage}")
        emit(stage, "complete", f"Finished {stage}", 1)
    figure = Figure("test", "box", template, 89, 60, 600, "Caption", files={"png": "figure.png"})
    secondary = Figure("secondary", "line", template, 89, 60, 600, "Caption", files={"svg": "other.svg"})
    for name in ("figure.png", "other.svg", "bundle.zip", "manifest.json", "internal.txt"):
        (output_dir / name).write_bytes(b"test")
    replication = Replication("biological", "Sample", None, 4, 1)
    dataset = DatasetResult(
        inputs[0].name, 8, [{"x": 1}], [Column("x", "signal", None, "integer", 1)],
        Design({"condition": ["A", "B"]}, "x", None, None, None, True, "Sample", None, replication, "paired_t"),
        Stats("Paired t-test", 1.0, (3,), 0.2, None, None, "Cohen's d", 0.5, None, {}, 4),
        figure, Report("Method", "Result", ["Caption"], [ComplianceCheck("test", True, "ok")]),
        Bundle("bundle.zip", "reproduce.py", "requirements.txt", manifest_path="manifest.json"),
        figures=[figure, secondary],
    )
    return JobResult([dataset], [Decision("ingest", "parsed", "recognized header")], template, dict.fromkeys(STAGES, 1.0))


@pytest.fixture
def settings(tmp_path: Path):
    return Settings(tmp_path, runner="api.test_jobs:run_test_pipeline")


def submit(client, data=b"sample", *, config="{}", template="nature"):
    response = client.post("/jobs", files=[("files", ("signal.csv", data))], data={"config": config, "template": template})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    stream = client.get(f"/jobs/{job_id}/events")
    assert stream.status_code == 200
    job = client.get(f"/jobs/{job_id}").json()
    return job, stream.text


def test_live_replay_resume_and_artifact_policy(settings):
    with TestClient(create_app(settings)) as client:
        live, stream = submit(client)
        assert live["status"] == "complete" and live["source"] == "live"
        assert "event: done" in stream
        assert json.loads(stream.split("data: ", 1)[1].splitlines()[0]) == live["events"][0]
        job_id = live["job_id"]
        resumed = client.get(f"/jobs/{job_id}/events", headers={"Last-Event-ID": "13"}).text
        assert [line for line in resumed.splitlines() if line.startswith("id:")] == ["id: 14"]
        assert client.get(f"/artifacts/{job_id}/figure.png").content == b"test"
        assert client.get(f"/artifacts/{job_id}/other.svg").content == b"test"
        assert client.get(f"/artifacts/{job_id}/manifest.json").content == b"test"
        assert client.get(f"/artifacts/{job_id}/internal.txt").status_code == 404
        replay, _ = submit(client)
        assert replay["source"] == "cache" and replay["result"] == live["result"]
        assert all(event["job_id"] == replay["job_id"] for event in replay["events"])
        assert submit(client, b"samplE")[0]["source"] == "live"
        assert submit(client, config='{"a":1,"b":2}')[0]["source"] == "live"
        assert submit(client, config='{"b":2,"a":1}')[0]["source"] == "cache"
        assert submit(client, template="acs")[0]["source"] == "live"
        for figure in settings.data_dir.glob("cache/*/artifacts/figure.png"):
            figure.unlink()
        assert submit(client)[0]["source"] == "live"
    with TestClient(create_app(Settings(settings.data_dir, settings.runner, demo_mode=True))) as demo:
        assert demo.get("/health").json()["demo_mode"]
        assert submit(demo)[0]["source"] == "demo"
        missing, _ = submit(demo, b"not warmed")
        assert missing["status"] == "failed" and "prewarmed" in missing["error"]


def test_demo_inventory_never_offers_a_partial_fixture_set(settings):
    fixtures = ensure_fixtures(settings.fixtures)
    with TestClient(create_app(settings)) as client:
        response = client.get("/demo-files")
        assert response.status_code == 200
        assert [entry["name"] for entry in response.json()["files"]] == list(DEMO_NAMES)
        assert client.get(response.json()["files"][0]["url"]).content == fixtures[0].read_bytes()

        fixtures[-1].unlink()
        response = client.get("/demo-files")
        assert response.status_code == 503
        assert "incomplete" in response.json()["detail"]


@pytest.mark.parametrize(
    ("files", "data", "detail"),
    [
        ([("files", ("empty.csv", b""))], {}, "empty"),
        ([("files", ("bad/name.csv", b"x"))], {}, "filename"),
        ([("files", ("sample.csv", b"a")), ("files", ("Sample.csv", b"b"))], {}, "distinct"),
        ([("files", ("sample.csv", b"a"))], {"config": '{"x":1e500}'}, "finite"),
        ([("files", ("sample.csv", b"a"))], {"config": r'{"x":"\ud800"}'}, "finite"),
        ([("files", ("sample.csv", b"a"))], {"template": "unknown"}, "Nature"),
    ],
)
def test_rejects_invalid_uploads(settings, files, data, detail):
    with TestClient(create_app(settings)) as client:
        rejected = client.post("/jobs", files=files, data=data)
        assert rejected.status_code == 422
        assert detail in rejected.json()["detail"]
        assert list((settings.data_dir / "uploads").iterdir()) == []
