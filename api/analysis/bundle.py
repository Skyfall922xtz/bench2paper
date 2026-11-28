"""Build an extractable bundle containing the inputs, runtime, and figure checksums."""

import hashlib
import json
import platform
import shutil
from dataclasses import asdict
from importlib.metadata import distribution
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from PIL import Image

from contracts import Bundle, Decision, Figure, Ingest, Report, Stats

from .study import Study

_RUNTIME = ("matplotlib", "numpy", "openpyxl", "packaging", "pillow", "scipy")
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)
_REPRODUCE = """\
#!/usr/bin/env python3
import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from api.analysis import run_pipeline
from api.analysis.bundle import pixel_checksum

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description="Reproduce this bench2paper dataset.")
parser.add_argument("--output", type=Path, default=root / "reproduced")
arguments = parser.parse_args()
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
source = root / "input" / manifest["input"]["name"]
with source.open("rb") as stream:
    checksum = hashlib.file_digest(stream, "sha256").hexdigest()
if checksum != manifest["input"]["sha256"]:
    parser.exit(1, "Input SHA-256 does not match the manifest.\\n")

job = run_pipeline([source], manifest["config"], manifest["template"], arguments.output)
dataset = job.datasets[0]
print(json.dumps(asdict(dataset.stats), indent=2))
actual = pixel_checksum(arguments.output / dataset.figure.artifacts["png"])
if actual != manifest["figure"]["png_pixel_sha256"]:
    parser.exit(1, "Figure pixels differ from the manifest. Compare the recorded runtime and package versions.\\n")
print(f"Verified SHA-256 for the input bytes and rendered pixels. Outputs: {arguments.output}")
"""
_README = """\
# Reproduce this dataset

The archive contains the original input, normalized observations, analysis code, figure exports and manifest.
The manifest records the input digest, selected template, decision log, statistical results and rendered-pixel digest.
Use the Python version recorded in the manifest to install the pinned requirements, then run the script:

    python -m venv .venv
    . .venv/bin/activate
    python -m pip install -r requirements.txt
    python reproduce.py

On Windows, activate the environment with `.venv\\Scripts\\activate`.
The script writes regenerated outputs to `reproduced/` and verifies the input and figure pixel digests.
The pixel digest checks rendering exactly and can differ across operating systems or rendering runtimes.
"""


def _locked_requirements() -> dict[str, str]:
    requirements = {}
    pending = set(_RUNTIME)
    while pending:
        name = pending.pop()
        if name in requirements:
            continue
        package = distribution(name)
        requirements[name] = package.version
        for value in package.requires or []:
            requirement = Requirement(value)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.add(canonicalize_name(requirement.name))
    return dict(sorted(requirements.items()))


def _checksum(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def pixel_checksum(path: Path) -> str:
    with Image.open(path) as image:
        pixels = image.convert("RGBA")
        payload = f"{pixels.width}×{pixels.height}\n".encode() + pixels.tobytes()
    return hashlib.sha256(payload).hexdigest()


def _zip_info(name: str) -> ZipInfo:
    info = ZipInfo(name, _FIXED_DATE)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    return info


def _write_file(archive: ZipFile, name: str, path: Path) -> None:
    with path.open("rb") as source, archive.open(_zip_info(name), "w") as destination:
        shutil.copyfileobj(source, destination)


def _json(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"


def write_bundle(
    source: Path, ingested: Ingest, study: Study, stats: Stats, figure: Figure, report: Report,
    config: dict, decisions: list[Decision], output_dir: Path, relative: str,
) -> Bundle:
    input_digest = _checksum(source)
    runtime = _locked_requirements()
    formats = {extension: output_dir / Path(path).name for extension, path in figure.artifacts.items()}
    manifest = {
        "schema_version": 1,
        "engine": "bench2paper built-in integration runner",
        "runtime": {"python": platform.python_version(), "platform": platform.platform(), "packages": runtime},
        "input": {"name": source.name, "sha256": input_digest, "adapter": ingested.adapter, "rows": len(ingested.rows)},
        "config": config,
        "template": figure.template,
        "columns": [asdict(column) for column in ingested.columns],
        "raw_metadata": ingested.raw_metadata,
        "design": asdict(study.design),
        "stats": asdict(stats),
        "figure": {
            "title": figure.title,
            "spec": figure.spec,
            "artifacts": {name: {"file": f"figures/{path.name}", "sha256": _checksum(path)} for name, path in formats.items()},
            "png_pixel_sha256": pixel_checksum(formats["png"]),
        },
        "report": asdict(report),
        "decisions": [asdict(decision) for decision in decisions],
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(_json(manifest), encoding="utf-8")
    source_root = Path(__file__).resolve().parents[2]
    archive_path = output_dir / "reproducibility.zip"
    with ZipFile(archive_path, "w") as archive:
        for name, data in {
            "README.md": _README,
            "reproduce.py": _REPRODUCE,
            "requirements.txt": "".join(f"{package}=={installed}\n" for package, installed in runtime.items()),
            "api/__init__.py": "",
            "normalized-observations.json": _json(study.observations),
        }.items():
            archive.writestr(_zip_info(name), data)
        _write_file(archive, "manifest.json", manifest_path)
        _write_file(archive, "contracts.py", source_root / "contracts.py")
        _write_file(archive, f"input/{source.name}", source)
        for path in sorted(Path(__file__).parent.glob("*.py")):
            if not path.name.startswith("test_"):
                _write_file(archive, f"api/analysis/{path.name}", path)
        for path in formats.values():
            _write_file(archive, f"figures/{path.name}", path)
    return Bundle(f"{relative}/{archive_path.name}", f"{relative}/{manifest_path.name}", input_digest)
