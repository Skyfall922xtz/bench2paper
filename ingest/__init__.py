"""Ingest layer (P1): three-tier ingestion front door.

Tier 1 typed adapters -> Tier 2 generic inference -> Tier 3 synthesized YAML
adapters (validated on a held-out file before being trusted/registered).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from contracts import Ingest

from .containers import RawGrid, load_grid
from .errors import AdapterError, IngestError, SynthesisError, UnsupportedContainer, ValidationError
from .registry import AdapterRegistry, default_registry

__all__ = [
    "load_grid", "RawGrid", "AdapterRegistry", "default_registry",
    "file_sha256", "ingest_file",
    "IngestError", "AdapterError", "UnsupportedContainer", "ValidationError", "SynthesisError",
]


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def ingest_file(path: str | Path, registry: AdapterRegistry | None = None) -> Ingest:
    """Sniff -> resolve adapter -> parse. Raises on unsupported/unknown formats."""
    grid = load_grid(path)
    reg = registry or default_registry()
    adapter, score, dec = reg.resolve(grid)
    sha = file_sha256(path)
    ing = adapter.parse(grid, str(path), sha)
    ing.decisions = dec + ing.decisions
    return ing
