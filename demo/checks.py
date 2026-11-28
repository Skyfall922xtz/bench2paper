"""Run the three synthetic demos through the production API and check every stage."""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

from fastapi.testclient import TestClient

from api.main import Settings, create_app
from contracts import STAGES, TEMPLATES
from demo.fixtures import DEMO_NAMES, ensure_fixtures
from pipeline.adapter_inputs import ARCHIVED_RECIPE, COMPANION, EXAMPLE, HOLDOUT


def require(condition: object, description: str) -> None:
    if not condition:
        raise AssertionError(description)


@contextmanager
def client_for(settings: Settings):
    with TestClient(create_app(settings)) as client:
        yield client


def run(client: TestClient, inputs: list[Path], template: str, source: str | None = None) -> tuple[dict, float]:
    start = perf_counter()
    files = [("files", (path.name, path.read_bytes(), "application/octet-stream")) for path in inputs]
    submitted = client.post("/jobs", files=files, data={"template": template})
    require(submitted.status_code == 202, submitted.text)
    job_id = submitted.json()["job_id"]
    events_response = client.get(f"/jobs/{job_id}/events")
    require(events_response.status_code == 200, events_response.text)
    require("event: done" in events_response.text, f"Job {job_id} missed the terminal event.")
    snapshot = client.get(f"/jobs/{job_id}").json()
    elapsed = perf_counter() - start
    require(snapshot["status"] == "complete", snapshot.get("error") or f"Job {job_id} did not complete.")
    if source is not None:
        require(snapshot["source"] == source, f"Expected {source}, got {snapshot['source']}.")
    complete = [event["stage"] for event in snapshot["events"] if event["status"] == "complete"]
    require(complete == list(STAGES), f"Unexpected stage order: {complete}")
    require(all(event["job_id"] == job_id for event in snapshot["events"]), "SSE job IDs differ from the snapshot.")
    require(snapshot["result"]["template"] == template, "Template does not match the selected journal.")
    if snapshot["source"] in ("cache", "demo"):
        require(elapsed < 2, f"Replay took {elapsed:.3f} seconds (limit: 2).")
    return snapshot, elapsed


def validate_result(client: TestClient, snapshot: dict, paths: list[Path], *, reproduce: bool = False) -> None:
    result = snapshot["result"]
    require(bool(result["decisions"]), "Decision log is empty.")
    timings = result["stage_timings_ms"]
    require(set(timings) == set(STAGES) and all(value >= 0 for value in timings.values()), "Stage timings are missing.")
    require(len(result["datasets"]) == len(paths), "Multipart result is incomplete.")
    for path, dataset in zip(sorted(paths, key=lambda item: item.name), result["datasets"], strict=True):
        name = dataset["filename"]
        require(name == path.name, f"Unexpected dataset {name}.")
        require(dataset["row_count"] >= len(dataset["preview"]) > 0, f"{name}: preview is empty.")
        require(len(dataset["preview"]) == min(20, dataset["row_count"]), f"{name}: preview has the wrong row count.")
        require(all(col["name"] and col["role"] and col["dtype"] for col in dataset["columns"]), f"{name}: schema is empty.")
        design = dataset["design"]
        require(design["response"] and (design["factors"] or design["dose_col"]), f"{name}: design is incomplete.")
        require(stats := dataset["stats"], f"{name}: statistics are missing.")
        require(stats["test"] and math.isfinite(stats["statistic"]), f"{name}: no finite test statistic.")
        if path.name == "plate_run_07.xlsx":
            alt = stats["alt"]
            require(design["test_family"] == "mixedlm" and design["replication"]["n_bio"] == 6 and alt,
                    f"{name}: expected a mixed model on six mice and a naive well-level comparison.")
            require(alt["n_used"] > design["replication"]["n_bio"] and alt["p"] is not None and stats["p"] is not None
                    and alt["p"] < 0.05 < stats["p"], f"{name}: expected the canonical pseudoreplication flip.")
        elif path.name == "unknown_a.txt":
            fit = stats["dose_fit"]
            require(design["test_family"] == "4pl" and fit and fit["ec50_ci"],
                    f"{name}: expected a 4PL fit with an EC50 confidence interval.")
            require(0 < fit["ec50_ci"][0] <= fit["ec50"] <= fit["ec50_ci"][1],
                    f"{name}: invalid EC50 confidence interval.")
        else:
            require(design["pairing"] and stats["p"] is not None and 0 <= stats["p"] <= 1,
                    f"{name}: paired Ct result is incomplete.")
        report = dataset["report"]
        require(report["methods"].strip() and report["results"].strip() and all(report["captions"]),
                f"{name}: paper has empty sections.")
        require(report["captions"] and report["compliance"], f"{name}: captions or compliance checks are empty.")
        failed_checks = [item["rule"] for item in report["compliance"] if not item["passed"]]
        require(not failed_checks, f"{name}: journal preset checks failed: {failed_checks}.")
        if path.name == "unknown_a.txt":
            receipt = dataset["ingest"]["adapter_validation"]
            require(receipt and receipt["yaml"] and receipt["checks"], f"{name}: missing held-out adapter receipt.")
            require(all(check["passed"] for check in receipt["checks"]), f"{name}: held-out validation failed.")
        figures = dataset["figures"] or [dataset["figure"]]
        prefix = f"/artifacts/{snapshot['job_id']}/"

        def download(relative_path: str) -> bytes:
            response = client.get(prefix + relative_path)
            require(response.status_code == 200 and bool(response.content), f"{name}: could not download {relative_path}.")
            return response.content

        for figure in figures:
            require(figure["spec"] and len(figure["buffer_sha256"]) == 64, f"{name}: figure provenance is missing.")
            require(set(figure["files"]) >= {"png", "svg", "pdf", "tiff"}, f"{name}: missing figure exports.")
            for relative_path in figure["files"].values():
                download(relative_path)
        bundle = dataset["bundle"]
        manifest = json.loads(download(bundle["manifest_path"]))
        expected_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        require(bundle["input_hashes"].get(name) == expected_hash and manifest["input"]["sha256"] == expected_hash,
                f"{name}: manifest hash does not match the upload.")
        with ZipFile(BytesIO(download(bundle["archive"]))) as archive:
            require(archive.testzip() is None, f"{name}: reproducibility ZIP is corrupt.")
            require("reproduce.py" in archive.namelist(), f"{name}: reproduce.py is missing.")
            if name == EXAMPLE:
                validation_files = {item.as_posix() for item in (ARCHIVED_RECIPE, COMPANION, HOLDOUT)}
                require(set(manifest["adapter_validation_hashes"]) == validation_files,
                        f"{name}: the archived validation inputs are incomplete.")
                for relative, digest in manifest["adapter_validation_hashes"].items():
                    require(hashlib.sha256(archive.read(relative)).hexdigest() == digest,
                            f"{name}: validation asset {relative} does not match its checksum.")
                require(f"data/{EXAMPLE}" not in archive.namelist(),
                        f"{name}: the archive must validate the actual bundled analysis input.")
            if reproduce:
                # The archive must choose its recorded engines even if the shell is configured differently.
                environment = dict(os.environ, BENCH2PAPER_P2_DESIGN="invalid_design:infer",
                                   BENCH2PAPER_P2_STATS="invalid_stats:analyze")
                with TemporaryDirectory(prefix="bench2paper-reproduce-") as extracted:
                    archive.extractall(extracted)
                    verified = subprocess.run(
                        [sys.executable, "reproduce.py"], cwd=extracted, env=environment,
                        capture_output=True, encoding="utf-8", errors="replace", timeout=180,
                    )
                    require(verified.returncode == 0, f"{name}: reproduction failed: {verified.stdout}{verified.stderr}")
    print("  " + "  ".join(f"{stage} {timings[stage]:.1f} ms" for stage in STAGES))


def demo_matrix(fixtures: list[Path]):
    for template in TEMPLATES:
        for size in range(1, len(fixtures) + 1):
            for inputs in combinations(fixtures, size):
                yield template, list(inputs)


def verify_matrix(settings: Settings, fixtures: list[Path], *, offline: bool) -> None:
    with client_for(replace(settings, demo_mode=offline)) as client:
        inventory = client.get("/demo-files")
        require(inventory.status_code == 200, inventory.text)
        offered = inventory.json()["files"]
        require([item["name"] for item in offered] == [path.name for path in fixtures],
                "The dashboard does not offer all canonical example files.")
        for item, path in zip(offered, fixtures, strict=True):
            response = client.get(item["url"])
            require(response.status_code == 200 and response.content == path.read_bytes(),
                    f"The dashboard could not load the canonical fixture {path.name}.")
        for template, inputs in demo_matrix(fixtures):
            label = " + ".join(path.name for path in inputs)
            print(f"{template} {label}", flush=True)
            snapshot, elapsed = run(client, inputs, template, "demo" if offline else None)
            print(f"  {snapshot['source']} ({elapsed:.3f}s)", flush=True)
            reproduce = offline and template == "nature" and len(inputs) == 1 and inputs[0].name == EXAMPLE
            validate_result(client, snapshot, inputs, reproduce=reproduce)


def end_to_end(settings: Settings, fixtures: list[Path]) -> None:
    with client_for(replace(settings, demo_mode=False)) as client:
        for inputs in [*([path] for path in fixtures), fixtures]:
            label = " + ".join(path.name for path in inputs)
            live, elapsed = run(client, inputs, "nature", "live")
            print(f"{label}: live {elapsed:.3f}s")
            validate_result(client, live, inputs, reproduce=len(inputs) == 1 and settings.runner == "pipeline.run:run_pipeline")
            replay, elapsed = run(client, list(reversed(inputs)), "nature", "cache")
            print(f"{label}: replay {elapsed:.3f}s")
            require(live["result"] == replay["result"], "Cached data differs from the live result.")
        alternative, _ = run(client, [fixtures[0]], "acs", "live")
        validate_result(client, alternative, [fixtures[0]])
        changed = settings.data_dir / "changed" / fixtures[1].name
        changed.parent.mkdir()
        changed.write_bytes(fixtures[1].read_bytes() + b"\n")
        run(client, [changed], "nature", "live")
    with client_for(replace(settings, demo_mode=True)) as demo:
        for path in fixtures:
            _, elapsed = run(demo, [path], "nature", "demo")
            print(f"{path.name}: offline demo replay {elapsed:.3f}s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("demo1", "prewarm", "verify-demo", "e2e"))
    arguments = parser.parse_args()
    settings = Settings.from_env()
    if arguments.action == "e2e":
        with TemporaryDirectory(prefix="bench2paper-e2e-") as tmp:
            isolated = replace(settings, data_dir=Path(tmp))
            end_to_end(isolated, ensure_fixtures(isolated.fixtures))
    elif arguments.action == "verify-demo":
        verify_matrix(settings, [settings.fixtures / name for name in DEMO_NAMES], offline=True)
    else:
        fixtures = ensure_fixtures(settings.fixtures)
        if arguments.action == "prewarm":
            verify_matrix(settings, fixtures, offline=False)
        else:
            with client_for(replace(settings, demo_mode=False)) as client:
                snapshot, elapsed = run(client, [fixtures[0]], "nature")
                print(f"nature {fixtures[0].name}: {snapshot['source']} ({elapsed:.3f}s)")
                validate_result(client, snapshot, [fixtures[0]])


if __name__ == "__main__":
    os.environ.setdefault("MPLBACKEND", "Agg")
    main()
