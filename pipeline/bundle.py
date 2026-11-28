"""Create a reproducible package from canonical stage outputs."""

from hashlib import file_digest, sha256
from importlib.metadata import distribution
from platform import platform, python_version
from pathlib import Path
from shutil import copyfileobj
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from contracts import Bundle, Decision, Design, Figure, Ingest, Report, Stats, to_dict, to_json

from .adapter_inputs import ARCHIVED_RECIPE, COMPANION, HOLDOUT
from .p2_boundary import P2Stages

ARCHIVE_SCHEMA_VERSION = 3
_ROOT = Path(__file__).resolve().parents[1]
_PACKAGES = ("pipeline", "ingest", "schema", "design", "stats", "viz", "qc", "narrative", "prov")
_RUNTIME = ("matplotlib", "numpy", "openpyxl", "packaging", "pandas", "pillow", "pingouin", "pint", "pyyaml", "scipy", "statsmodels")
_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
_REPRODUCE = """\
import argparse
import hashlib
import json
import os
from pathlib import Path

from contracts import to_dict
from pipeline.run import run_pipeline

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description="Regenerate and verify this dataset.")
parser.add_argument("--output", type=Path, default=root / "reproduced")
args = parser.parse_args()
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
source = root / "input" / manifest["input"]["name"]
def verify(path, digest, label):
    try:
        with path.open("rb") as handle:
            matches = hashlib.file_digest(handle, "sha256").hexdigest() == digest
    except OSError:
        matches = False
    if not matches:
        parser.exit(1, f"{label} SHA-256 does not match the manifest.\\n")

verify(source, manifest["input"]["sha256"], "Input")
for relative_path, digest in manifest.get("adapter_validation_hashes", {}).items():
    verify(root / relative_path, digest, relative_path)
output = args.output.resolve()
os.chdir(root)
for variable, entry_point in manifest["p2_entry_points"].items():
    os.environ[variable] = entry_point
result = run_pipeline([source], manifest["config"], manifest["template"], output).datasets[0]
statistics = to_dict(result.stats)
expected_stats = manifest["stats"]
for field in ("test", "statistic", "p", "p_adj", "df", "ci", "effect_size", "n_used"):
    if statistics[field] != expected_stats[field]:
        parser.exit(1, f"Computed statistics differ in {field}.\\n")
actual = [figure.buffer_sha256 for figure in result.figures or [result.figure]]
expected = [figure["buffer_sha256"] for figure in manifest["figures"]]
if actual != expected:
    parser.exit(1, "Figure pixels differ. Use the recorded package versions and rendering platform.\\n")
print("REPRODUCED: Verified the input checksum, core statistics, and all figure pixel hashes.")
"""


def _requirements() -> dict[str, str]:
    versions: dict[str, str] = {}
    pending = set(_RUNTIME)
    while pending:
        name = pending.pop()
        if name in versions:
            continue
        installed = distribution(name)
        versions[name] = installed.version
        for dependency in installed.requires or ():
            requirement = Requirement(dependency)
            if requirement.marker is None or requirement.marker.evaluate({"extra": ""}):
                pending.add(canonicalize_name(requirement.name))
    return dict(sorted(versions.items()))


def _zip_entry(name: str) -> ZipInfo:
    entry = ZipInfo(name, _TIMESTAMP)
    entry.compress_type = ZIP_DEFLATED
    entry.external_attr = 0o100644 << 16
    return entry


def _archive_file(archive: ZipFile, name: str, path: Path) -> None:
    with path.open("rb") as source, archive.open(_zip_entry(name), "w") as stored:
        copyfileobj(source, stored)


def _archive_source(archive: ZipFile) -> None:
    _archive_file(archive, "contracts.py", _ROOT / "contracts.py")
    for package in _PACKAGES:
        for source in sorted((_ROOT / package).rglob("*.py")):
            if not source.name.startswith("test_"):
                _archive_file(archive, source.relative_to(_ROOT).as_posix(), source)
    selftest_goldens = _ROOT / "stats" / "selftest_goldens.json"
    if selftest_goldens.is_file():
        _archive_file(archive, selftest_goldens.relative_to(_ROOT).as_posix(), selftest_goldens)


def write_bundle(
    source: Path, ingest: Ingest, design: Design, stats: Stats, figures: list[Figure], report: Report,
    config: dict, template: str, decisions: list[Decision], output: Path, segment: str, publication: Bundle,
) -> Bundle:
    versions = _requirements()
    with source.open("rb") as handle:
        checksum = file_digest(handle, "sha256").hexdigest()
    if checksum != ingest.sha256:
        raise ValueError("The input checksum changed after ingestion.")
    hashes = publication.figure_hashes
    stages = P2Stages.from_env()
    validation_assets: dict[str, bytes] = {}
    if ingest.adapter_validation is not None:
        validation_assets = {
            ARCHIVED_RECIPE.as_posix(): ingest.adapter_validation.yaml.encode("utf-8"),
            COMPANION.as_posix(): (_ROOT / COMPANION).read_bytes(),
            HOLDOUT.as_posix(): (_ROOT / HOLDOUT).read_bytes(),
        }
    payload = {
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "input": {"name": source.name, "sha256": checksum, "adapter": ingest.adapter_id, "rows": ingest.row_count},
        "config": config,
        "template": template,
        "runtime": {"python": python_version(), "platform": platform()},
        "requirements": versions,
        "p2_entry_points": {
            "BENCH2PAPER_P2_DESIGN": stages.design_reference,
            "BENCH2PAPER_P2_STATS": stages.stats_reference,
        },
        "raw_metadata": ingest.raw_metadata,
        "adapter_validation": to_dict(ingest.adapter_validation),
        "adapter_validation_hashes": {name: sha256(content).hexdigest() for name, content in validation_assets.items()},
        "columns": to_dict(ingest.columns),
        "design": to_dict(design),
        "stats": to_dict(stats),
        "figures": to_dict(figures),
        "publication_pixel_hashes": hashes,
        "report": to_dict(report),
        "decisions": to_dict(decisions),
    }
    manifest_path, archive_path = f"{segment}/manifest.json", f"{segment}/reproducibility.zip"
    serialized = to_json(payload) + "\n"
    (output / manifest_path).write_text(serialized, encoding="utf-8", newline="\n")
    with ZipFile(output / archive_path, "w") as archive:
        texts = {
            "manifest.json": serialized,
            "requirements.txt": "".join(f"{name}=={version}\n" for name, version in versions.items()),
            "reproduce.py": _REPRODUCE,
            "README.md": "Install requirements.txt, then run python reproduce.py from this directory.\n",
        }
        for name, value in texts.items():
            archive.writestr(_zip_entry(name), value)
        for name, content in validation_assets.items():
            archive.writestr(_zip_entry(name), content)
        _archive_file(archive, f"input/{source.name}", source)
        for figure in figures:
            for relative in figure.files.values():
                _archive_file(archive, f"figures/{Path(relative).name}", output / relative)
        _archive_source(archive)
    return Bundle(archive_path, "reproduce.py", "requirements.txt", {source.name: checksum}, decisions, hashes, payload, manifest_path)
