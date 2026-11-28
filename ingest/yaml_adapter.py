"""Tier-3 YAML adapter executor: a validated spec becomes a real Adapter.

The synthesizer proposes a spec (LLM or structural), the validator proves it
on a held-out file, and this module executes it: fixed header row, declared
roles/units, locale-aware coercion via the shared schema.typing machinery.
Specs fail loudly (AdapterError) rather than guess when the file disagrees.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from contracts import Column, Decision, Ingest
from ingest.containers import RawGrid
from ingest.errors import AdapterError
from schema import metadata as md
from schema import typing as styping
from schema.inference import SchemaResult

from .adapters.base import Adapter, build_ingest

_ROLES = {"signal", "time", "dose", "well", "sample", "replicate", "factor", "block", "other"}
_CONTAINERS = {"csv", "tsv", "xlsx", "json"}


def _validate_spec(spec: Any) -> dict:
    """Shape-check a raw spec dict; return a normalized copy. Raises AdapterError."""
    if not isinstance(spec, dict):
        raise AdapterError(f"adapter spec must be a mapping, got {type(spec).__name__}")
    out = dict(spec)
    for key in ("adapter", "container", "header_row", "columns"):
        if key not in out:
            raise AdapterError(f"adapter spec missing required key {key!r}")
    if not isinstance(out["adapter"], str) or not out["adapter"].strip():
        raise AdapterError("adapter spec 'adapter' must be a non-empty string")
    if out["container"] not in _CONTAINERS:
        raise AdapterError(f"adapter spec container {out['container']!r} not in {sorted(_CONTAINERS)}")
    hr = out["header_row"]
    if not isinstance(hr, int) or isinstance(hr, bool) or hr < 0:
        raise AdapterError(f"adapter spec header_row must be a non-negative int, got {hr!r}")
    out.setdefault("skip_rows", 0)
    out.setdefault("decimal", ".")
    sr = out["skip_rows"]
    if not isinstance(sr, int) or isinstance(sr, bool) or sr < 0:
        raise AdapterError(f"adapter spec skip_rows must be a non-negative int, got {sr!r}")
    if out["decimal"] not in (".", ","):
        raise AdapterError(f"adapter spec decimal must be '.' or ',', got {out['decimal']!r}")
    cols = out["columns"]
    if not isinstance(cols, dict) or not cols:
        raise AdapterError("adapter spec 'columns' must be a non-empty mapping")
    norm_cols: dict[str, dict] = {}
    for name, cs in cols.items():
        if not isinstance(cs, dict) or "role" not in cs:
            raise AdapterError(f"column {name!r} spec must be a mapping with a 'role'")
        if cs["role"] not in _ROLES:
            raise AdapterError(f"column {name!r} role {cs['role']!r} not in {sorted(_ROLES)}")
        unit = cs.get("unit")
        if unit is not None and not isinstance(unit, str):
            raise AdapterError(f"column {name!r} unit must be a string or null, got {unit!r}")
        norm_cols[str(name)] = {"role": cs["role"], "unit": unit}
    out["columns"] = norm_cols
    delim = out.get("delimiter")
    if delim is not None and not isinstance(delim, str):
        raise AdapterError(f"adapter spec 'delimiter' must be a string or null, got {delim!r}")
    return out


def spec_from_yaml(text: str) -> dict:
    """Parse + shape-check a YAML adapter spec. Raises AdapterError on garbage."""
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise AdapterError(f"adapter YAML did not parse: {exc}") from exc
    return _validate_spec(raw)


def dump_yaml(spec: dict) -> str:
    """Serialize a spec preserving key order (adapter/container/... first)."""
    return yaml.safe_dump(spec, sort_keys=False)


def load_yaml_adapter(path: str | Path) -> YamlAdapter:
    return YamlAdapter(spec_from_yaml(Path(path).read_text(encoding="utf-8")))


class YamlAdapter(Adapter):
    """Executes one validated YAML spec against a RawGrid."""

    def __init__(self, spec: dict) -> None:
        self.spec = _validate_spec(spec)
        self.id = self.spec["adapter"]

    def sniff(self, grid: RawGrid) -> float:
        if grid.container != self.spec["container"]:
            return 0.0
        hr = self.spec["header_row"]
        rows = grid.primary.rows
        if not 0 <= hr < len(rows):
            return 0.0
        cells = {("" if c is None else str(c).strip().lower()) for c in rows[hr]}
        wanted = {name.lower() for name in self.spec["columns"]}
        return 0.9 if wanted <= cells else 0.0

    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        rows = grid.primary.rows
        hr = self.spec["header_row"]
        if not 0 <= hr < len(rows):
            raise AdapterError(f"{self.id}: header_row {hr} out of range (file has {len(rows)} rows)")
        headers = ["" if c is None else str(c).strip() for c in rows[hr]]
        lower = [h.lower() for h in headers]
        indices: dict[str, int] = {}
        missing: list[str] = []
        for name in self.spec["columns"]:
            if name.lower() in lower:
                indices[name] = lower.index(name.lower())
            else:
                missing.append(name)
        if missing:
            raise AdapterError(f"{self.id}: declared columns missing from header row {hr}: {missing}")

        start = max(hr + 1, self.spec["skip_rows"])
        data = [r for r in rows[start:] if any(c is not None and str(c).strip() != "" for c in r)]
        decimal_comma = self.spec["decimal"] == ","

        columns: list[Column] = []
        decisions: list[Decision] = []
        table_data: dict[str, list] = {}
        for name, cs in self.spec["columns"].items():
            idx = indices[name]
            values = [(r[idx] if idx < len(r) else None) for r in data]
            dtype, _ = styping.infer_dtype(values, decimal_comma)
            role, unit = cs["role"], cs.get("unit")
            columns.append(Column(name=name, role=role, unit=unit, dtype=dtype, confidence=0.95))  # type: ignore[arg-type]
            decisions.append(Decision(
                "schema", f"column {name!r} -> {role} [{unit or '-'}] ({dtype})",
                "synthesized YAML spec (held-out validated)", 0.95,
            ))
            if dtype in ("numeric", "integer"):
                nums, _ = styping.coerce_numeric(values, decimal_comma)
                table_data[name] = nums
            elif dtype == "datetime":
                ts, _ = styping.parse_timestamps(values)
                table_data[name] = ts
            elif dtype == "boolean":
                table_data[name] = [
                    None if v is None or str(v).strip() == "" else str(v).strip().lower() in {"true", "yes", "1"}
                    for v in values
                ]
            else:
                table_data[name] = [None if v is None else str(v).strip() for v in values]

        sr = SchemaResult(
            columns=columns,
            table=pd.DataFrame(table_data),
            decisions=decisions,
            decimal_comma=decimal_comma,
            header_idx=hr,
            metadata=md.harvest_metadata(rows, hr),
            confidence=0.95,
        )
        delim = self.spec.get("delimiter") or grid.delimiter
        extra = [Decision("sniff", "synthesized adapter applied", f"YAML spec {self.id} passed held-out validation", 0.95)]
        extra_meta = {
            "_delimiter": delim or "none",
            ("_sheet" if grid.container == "xlsx" else "_table"): grid.primary.name,
        }
        return build_ingest(path, sha256, grid.container, self.id, sr, extra, extra_meta, confidence=0.95)