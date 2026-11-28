"""Tier-2 generic adapter: deterministic schema inference for the long tail.

Handles any delimited text / xlsx / json table via header detection, junk-row
harvest, locale typing, pint units, and role inference. It is the registry
fallback and the engine the synthesizer bootstraps from.
"""
from __future__ import annotations

from contracts import Decision, Ingest
from ingest.containers import RawGrid
from schema.inference import infer_schema_auto

from .base import Adapter, build_ingest


class GenericAdapter(Adapter):
    id = "generic_v1"

    def sniff(self, grid: RawGrid) -> float:
        if grid.container in ("csv", "tsv", "json", "xlsx"):
            return 0.4
        return 0.0

    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        sheet = grid.primary
        sr = infer_schema_auto(sheet.rows, grid.delimiter)
        extra = [Decision("sniff", "adapter=generic_v1", "Tier-2 deterministic schema inference", sr.confidence)]
        meta = {"_delimiter": grid.delimiter or "none", _sheet_key(grid): sheet.name}
        return build_ingest(path, sha256, grid.container, self.id, sr, extra, meta)


def _sheet_key(grid: RawGrid) -> str:
    return "_sheet" if grid.container == "xlsx" else "_table"
