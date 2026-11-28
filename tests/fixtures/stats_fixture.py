"""Canonical-data fixtures for the P3 figure engine.

Every ``(Design, Stats)`` here is produced by the production path -- P1
``ingest_file`` -> P2 ``analyze_ingest`` -- on the canonical ``data/`` files, so
``--fixture`` renders exactly what the instrument path renders and the tests
exercise the real ``Stats`` shape.  P3 computes no statistics of its own
(AGENTS.md: one engine per layer, one demo dataset).

Run ``python -m tests.fixtures.stats_fixture`` to dump Stats JSON for the CLI's
JSON-input path.
"""

from __future__ import annotations

import json
from pathlib import Path

from contracts import Design, Stats, to_dict
from pipeline.figure import source_from_instrument

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data"

# fixture name -> canonical instrument file
CANONICAL = {
    "plate": "plate_run_07.xlsx",   # 6 mice, 3/arm, 4 technical wells, T24 endpoint
    "dose": "unknown_a.txt",        # 12 doses x 3 replicates, 4PL
    "qpcr": "qpcr_ct.csv",          # 8 samples, Before/After (paired)
}
# CLI --fixture value -> canonical files rendered in one run
FIXTURES = {"plate": ("plate",), "dose": ("dose",), "demo": ("plate", "dose")}


def build(name: str) -> tuple[Design, Stats]:
    return source_from_instrument(DATA / CANONICAL[name])


def build_plate() -> tuple[Design, Stats]:
    return build("plate")


def build_dose() -> tuple[Design, Stats]:
    return build("dose")


def build_qpcr() -> tuple[Design, Stats]:
    return build("qpcr")


def sources(fixture: str):
    """``(sources, input_paths)`` for a CLI ``--fixture`` value."""
    paths = [DATA / CANONICAL[name] for name in FIXTURES[fixture]]
    return [source_from_instrument(p) for p in paths], paths


def dump_json(out_dir: Path | None = None) -> dict[str, Path]:
    out_dir = out_dir or HERE
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name in CANONICAL:
        design, stats = build(name)
        payload = {"design": to_dict(design), "stats": to_dict(stats)}
        p = out_dir / f"stats_{name}.json"
        p.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        paths[name] = p
    return paths


if __name__ == "__main__":
    for name, p in dump_json().items():
        print(f"wrote {name}: {p}")
