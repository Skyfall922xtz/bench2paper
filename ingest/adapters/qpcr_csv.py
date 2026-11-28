"""Tier-1 typed adapter: QuantStudio qPCR Ct exports (semicolon CSV, comma decimals).

Columns ``Sample;Target;Ct;Condition`` with the same samples measured Before and
After -> a paired design. The adapter asserts the comma-decimal locale (a
semicolon-delimited export uses ',' as the decimal mark) and applies qPCR domain
authority to the column roles. Fails loudly on a locale or column mismatch.
"""
from __future__ import annotations

import re
from typing import Any

from contracts import Column, Decision, Ingest
from ingest.containers import RawGrid
from ingest.errors import AdapterError
from schema.inference import infer_schema_auto

from .base import Adapter, build_ingest

_HEADER_LABELS = {"sample", "target", "ct", "condition"}
# qPCR domain authority: name -> role (confidence >= 0.95).
_DOMAIN_ROLES = {
    "Sample": "sample",
    "Target": "factor",
    "Ct": "signal",
    "Condition": "factor",
}
_DOMAIN_CONF = 0.97


def _cellstr(c: Any) -> str:
    return "" if c is None else str(c).strip()


def _row_labels(row: list[Any]) -> set[str]:
    return {_cellstr(c).lower() for c in row if _cellstr(c)}


def _text(rows: list[list[Any]]) -> str:
    return " ".join(_cellstr(c) for r in rows for c in r if _cellstr(c))


class QpcrCsvAdapter(Adapter):
    id = "qpcr_csv_v1"

    def sniff(self, grid: RawGrid) -> float:
        if grid.container not in ("csv", "tsv") or grid.delimiter != ";":
            return 0.0
        rows = grid.primary.rows
        header_ok = any(_HEADER_LABELS <= _row_labels(r) for r in rows[:30])
        text = _text(rows[:12]).lower()
        meta_ok = "quantstudio" in text or re.search(r"\bct\b", text) is not None
        return 0.95 if (header_ok or meta_ok) else 0.0

    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        if grid.delimiter != ";":
            raise AdapterError(f"qpcr_csv_v1 expects ';' delimiter, got {grid.delimiter!r}")
        sr = infer_schema_auto(grid.primary.rows, grid.delimiter)
        if not sr.decimal_comma:
            raise AdapterError(
                "qpcr_csv_v1: expected comma decimals (decimal_comma=True); locale mismatch, refusing to guess"
            )

        by_name = {c.name: c for c in sr.columns}
        missing = set(_DOMAIN_ROLES) - set(by_name)
        if missing:
            raise AdapterError(f"qpcr_csv_v1: missing required columns {sorted(missing)}")

        decisions: list[Decision] = [
            Decision(
                "sniff",
                "adapter=qpcr_csv_v1",
                "semicolon CSV + Sample/Target/Ct/Condition header (QuantStudio Ct export)",
                0.95,
            )
        ]
        domain_cols: list[Column] = []
        for c in sr.columns:
            role = _DOMAIN_ROLES.get(c.name)
            if role is None:
                domain_cols.append(c)  # keep any unexpected extra column as inferred
                continue
            domain_cols.append(Column(name=c.name, role=role, unit=c.unit, dtype=c.dtype, confidence=_DOMAIN_CONF))
            decisions.append(
                Decision(
                    "schema",
                    f"column {c.name!r} -> {role} (domain authority)",
                    "qPCR layout: Sample/Target/Ct/Condition",
                    _DOMAIN_CONF,
                )
            )

        # Paired-design authority: the same samples are measured under both conditions.
        table = sr.table
        samples = sorted(table["Sample"].dropna().unique())
        conditions = sorted(table["Condition"].dropna().unique())
        paired = all(
            set(table.loc[table["Sample"] == s, "Condition"]) >= {"Before", "After"}
            for s in samples
        )
        if paired:
            decisions.append(Decision(
                "design", "paired by Sample across Condition",
                f"all {len(samples)} samples measured under both Condition levels", 0.9,
            ))
        else:
            decisions.append(Decision(
                "design", "pairing not confirmed",
                f"conditions={conditions}; not every sample spans both levels", 0.5,
            ))
        decisions.append(
            Decision(
                "design",
                f"n_samples={len(samples)} conditions={conditions} paired={paired}",
                "each Sample measured under both Condition levels",
                0.9 if paired else 0.5,
            )
        )

        sr.columns = domain_cols
        sr.decisions = decisions + sr.decisions
        sr.confidence = 0.95
        extra_meta = {"_delimiter": grid.delimiter, "_table": grid.primary.name}
        return build_ingest(path, sha256, grid.container, self.id, sr, None, extra_meta, confidence=0.95)
