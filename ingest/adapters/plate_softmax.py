"""Tier-1 typed adapter: SoftMax Pro plate-reader kinetic exports (xlsx).

One sheet per timepoint (``T0``, ``T2``, ...), each carrying junk metadata rows
above a ``Well | Sample | Time [h] | Abs 450 | Arm`` header. The adapter stacks
every timepoint sheet into a single tidy long table and applies plate-layout
domain authority to the column roles. Standard/Blank wells are kept in the
table; the downstream design stage filters them. Fails loudly (HeaderNotFound /
AdapterError) rather than guessing when a sheet does not match the format.
"""
from __future__ import annotations

import re
from typing import Any

import pandas as pd

from contracts import Column, Decision, Ingest
from ingest.containers import RawGrid
from ingest.errors import AdapterError, HeaderNotFound
from schema import metadata as md
from schema.inference import SchemaResult, infer_schema

from .base import Adapter, build_ingest

_SHEET_RE = re.compile(r"^T\d+$")
_HEADER_LABELS = {"Well", "Abs 450", "Arm"}
# Plate-layout domain authority: name -> role (confidence >= 0.95).
_DOMAIN_ROLES = {
    "Well": "well",
    "Sample": "sample",
    "Time [h]": "time",
    "Abs 450": "signal",
    "Arm": "factor",
}
_DOMAIN_CONF = 0.97


def _cellstr(c: Any) -> str:
    return "" if c is None else str(c).strip()


def _row_labels(row: list[Any]) -> set[str]:
    return {_cellstr(c) for c in row if _cellstr(c)}


def _junk_text(rows: list[list[Any]]) -> str:
    return " ".join(_cellstr(c) for r in rows for c in r if _cellstr(c))


class PlateSoftmaxAdapter(Adapter):
    id = "plate_softmax_v1"

    def sniff(self, grid: RawGrid) -> float:
        if grid.container != "xlsx" or not grid.sheets:
            return 0.0
        if not all(_SHEET_RE.match(s.name) for s in grid.sheets):
            return 0.0
        header_ok = any(
            _HEADER_LABELS <= _row_labels(r)
            for s in grid.sheets
            for r in s.rows[:30]
        )
        if not header_ok:
            return 0.0
        junk = _junk_text([r for s in grid.sheets for r in s.rows[:8]]).lower()
        if "softmax" not in junk and "plate id" not in junk:
            return 0.0
        return 0.95

    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        if grid.container != "xlsx":
            raise AdapterError(f"plate_softmax_v1 expects xlsx, got {grid.container!r}")
        if not grid.sheets:
            raise AdapterError("plate_softmax_v1: workbook has no sheets")

        decisions: list[Decision] = [
            Decision(
                "sniff",
                "adapter=plate_softmax_v1",
                "xlsx + T# timepoint sheets + Well/Abs 450/Arm header + SoftMax/Plate ID metadata",
                0.95,
            )
        ]
        merged_meta: dict[str, str] = {}
        base_columns: list[Column] | None = None
        base_names: list[str] = []
        tables: list[pd.DataFrame] = []
        timepoints: list[tuple[str, int]] = []
        first_sr: SchemaResult | None = None

        for sheet in grid.sheets:
            if not _SHEET_RE.match(sheet.name):
                raise AdapterError(f"plate_softmax_v1: sheet {sheet.name!r} is not a T# timepoint")
            header_idx, hconf, _hdec = md.find_header_row(sheet.rows)
            if header_idx < 0:
                raise HeaderNotFound(f"sheet {sheet.name!r}: no confident header row in first 30 rows")
            meta = md.harvest_metadata(sheet.rows, header_idx)
            sr = infer_schema(sheet.rows, header_idx, None, meta)
            names = [c.name for c in sr.columns]
            # Validate raw signal cells are numeric (issue #14): coercion to None
            # must not silently hide non-numeric measurements.
            if "Abs 450" in names:
                sidx = names.index("Abs 450")
                bad = 0
                for r in sheet.rows[header_idx + 1:]:
                    v = r[sidx] if sidx < len(r) else None
                    if v is None or str(v).strip() == "":
                        continue
                    try:
                        float(str(v).strip().replace(",", "."))
                    except ValueError:
                        bad += 1
                if bad:
                    raise AdapterError(f"sheet {sheet.name!r}: signal column 'Abs 450' has {bad} non-numeric cell(s)")
            if base_columns is None:
                base_columns, base_names, first_sr = sr.columns, names, sr
            elif names != base_names:
                raise AdapterError(
                    f"sheet {sheet.name!r} columns {names} differ from sheet0 {base_names}; cannot stack"
                )

            # Timepoint authority comes from the sheet name; the Time [h] column must agree.
            t = int(sheet.name[1:])
            timepoints.append((sheet.name, t))
            if "Time [h]" in sr.table.columns:
                vals = {float(v) for v in sr.table["Time [h]"].dropna().unique()}
                if vals and vals != {float(t)}:
                    raise AdapterError(
                        f"sheet {sheet.name!r}: Time [h] values {sorted(vals)} != sheet timepoint {t}"
                    )

            decisions.append(
                Decision(
                    "schema",
                    f"sheet {sheet.name!r}: header_row={header_idx}",
                    "find_header_row label-ness + below-row consistency/numericness",
                    hconf,
                )
            )
            decisions.append(
                Decision(
                    "schema",
                    f"timepoint from sheet name {sheet.name} -> {t} h",
                    "T<digits> naming convention; Time [h] column agrees",
                    0.95,
                )
            )

            # Merge metadata; prefix duplicate keys with the sheet name to keep provenance.
            for k, v in meta.items():
                if k in merged_meta:
                    merged_meta[f"{sheet.name}.{k}"] = v
                else:
                    merged_meta[k] = v
            tables.append(sr.table)

        assert base_columns is not None and first_sr is not None
        stacked = pd.concat(tables, ignore_index=True)
        decisions.append(
            Decision(
                "schema",
                f"stacked {len(tables)} timepoint sheets",
                f"pd.concat -> {len(stacked)} tidy long rows ({', '.join(n for n, _ in timepoints)})",
                0.95,
            )
        )

        # Rebuild sheet0's Column list with typed domain authority (high confidence).
        domain_cols: list[Column] = []
        for c in base_columns:
            if c.name not in _DOMAIN_ROLES:
                raise AdapterError(
                    f"plate_softmax_v1: unexpected column {c.name!r}; expected {list(_DOMAIN_ROLES)}"
                )
            role = _DOMAIN_ROLES[c.name]
            domain_cols.append(Column(name=c.name, role=role, unit=c.unit, dtype=c.dtype, confidence=_DOMAIN_CONF))
            decisions.append(
                Decision(
                    "schema",
                    f"column {c.name!r} -> {role} (domain authority)",
                    "SoftMax plate layout: Well/Sample/Time [h]/Abs 450/Arm",
                    _DOMAIN_CONF,
                )
            )
        missing = set(_DOMAIN_ROLES) - {c.name for c in domain_cols}
        if missing:
            raise AdapterError(f"plate_softmax_v1: missing required columns {sorted(missing)}")

        combined = SchemaResult(
            columns=domain_cols,
            table=stacked,
            decisions=decisions,
            decimal_comma=first_sr.decimal_comma,
            header_idx=first_sr.header_idx,
            metadata=merged_meta,
            confidence=0.95,
            unit_meta=first_sr.unit_meta,
        )
        extra_meta = {"_delimiter": "none", "_sheets": ",".join(n for n, _ in timepoints)}
        return build_ingest(path, sha256, "xlsx", self.id, combined, None, extra_meta, confidence=0.95)
