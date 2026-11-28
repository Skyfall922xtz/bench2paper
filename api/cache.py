"""Store complete results and their artifacts as immutable cache entries."""

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from filelock import FileLock

CACHE_FORMAT = 2


@dataclass(frozen=True, slots=True)
class Input:
    name: str
    path: Path
    sha256: str


@dataclass(slots=True)
class Entry:
    result: dict[str, Any]
    events: list[dict[str, Any]]
    artifacts: Path


def cache_key(inputs: list[Input], config: dict[str, Any], template: str, revision: str) -> str:
    manifest = {
        "format": CACHE_FORMAT,
        "runner": revision,
        "inputs": sorted((item.name, item.sha256) for item in inputs),
        "config": config,
        "template": template,
    }
    canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def artifact_file(artifacts: Path, name: str) -> Path | None:
    target = (artifacts / name).resolve()
    return target if target.is_relative_to(artifacts.resolve()) and target.is_file() else None


def artifact_names(result: dict[str, Any]) -> set[str]:
    names = set()
    for dataset in result["datasets"]:
        for figure in [dataset["figure"], *dataset.get("figures", [])]:
            names.update(figure["files"].values())
        bundle = dataset["bundle"]
        names.add(bundle["archive"])
        if bundle.get("manifest_path"):
            names.add(bundle["manifest_path"])
    return names


class Cache:
    def __init__(self, directory: Path):
        self.directory = directory
        self.locks = directory / ".locks"
        self.locks.mkdir(parents=True, exist_ok=True)

    def read(self, key: str) -> Entry | None:
        directory = self.directory / key
        try:
            payload = json.loads((directory / "run.json").read_text(encoding="utf-8"))
            if payload["key"] != key or payload["format"] != CACHE_FORMAT:
                return None
            result = payload["result"]
            events = payload["events"]
            artifacts = directory / "artifacts"
            names = artifact_names(result)
            if not names or not events or not all(artifact_file(artifacts, name) for name in names):
                return None
            return Entry(result, events, artifacts)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def publish(self, staging: Path, key: str, result: dict[str, Any], events: list[dict[str, Any]]) -> Entry:
        artifacts = staging / "artifacts"
        names = artifact_names(result)
        if not names or not all(artifact_file(artifacts, name) for name in names):
            raise ValueError("The pipeline did not produce all the artifacts in its result.")
        payload = {"format": CACHE_FORMAT, "key": key, "result": result, "events": events}
        (staging / "run.json").write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        destination = self.directory / key
        invalid = None
        try:
            with FileLock(self.locks / key, timeout=15):
                entry = self.read(key)
                if entry is not None:
                    return entry
                if destination.exists():
                    invalid = self.directory / f".invalid-{uuid4().hex}"
                    destination.rename(invalid)
                staging.rename(destination)
        finally:
            if invalid is not None:
                shutil.rmtree(invalid, ignore_errors=True)
        return Entry(result, events, destination / "artifacts")
