"""Tier-1 typed adapter: PatchClamp scope traces (semicolon CSV, comma decimals).

Columns ``Time [ms];Vm [mV];Im [pA]`` — a voltage/current time series. The
adapter applies electrophysiology domain authority to roles and units (ms / mV /
pA) and harvests the ``SampleRate`` junk metadata into the decision log. Fails
loudly on a delimiter or column mismatch rather than guessing.
"""
from __future__ import annotations

from typing import Any

from contracts import Column, Decision, Ingest
from ingest.containers import RawGrid
from ingest.errors import AdapterError
from schema.inference import infer_schema_auto

from .base import Adapter, build_ingest

# Electrophysiology domain authority: name -> (role, unit), confidence >= 0.95.
_DOMAIN = {
    "Time [ms]": ("time", "ms"),
    "Vm [mV]": ("signal", "mV"),
    "Im [pA]": ("signal", "pA"),
}
_DOMAIN_CONF = 0.97


def _cellstr(c: Any) -> str:
    return "" if c is None else str(c).strip()


def _text(rows: list[list[Any]]) -> str:
    return " ".join(_cellstr(c) for r in rows for c in r if _cellstr(c))


class ScopeCsvAdapter(Adapter):
    id = "scope_csv_v1"

    def sniff(self, grid: RawGrid) -> float:
        if grid.container not in ("csv", "tsv") or grid.delimiter != ";":
            return 0.0
        rows = grid.primary.rows
        header_ok = False
        for r in rows[:30]:
            cells = [_cellstr(c).lower() for c in r if _cellstr(c)]
            joined = " ".join(cells)
            has_time = any(c.startswith("time") for c in cells)
            has_vm = any(c.startswith("vm") for c in cells)
            has_im = any(c.startswith("im") for c in cells)
            if has_time and has_vm and has_im and "mv" in joined and "pa" in joined:
                header_ok = True
                break
        text = _text(rows[:12]).lower()
        meta_ok = "patchclamp" in text or "unit: mv" in text or "samplerate" in text
        return 0.95 if (header_ok or meta_ok) else 0.0

    def parse(self, grid: RawGrid, path: str, sha256: str) -> Ingest:
        if grid.delimiter != ";":
            raise AdapterError(f"scope_csv_v1 expects ';' delimiter, got {grid.delimiter!r}")
        sr = infer_schema_auto(grid.primary.rows, grid.delimiter)

        by_name = {c.name: c for c in sr.columns}
        missing = set(_DOMAIN) - set(by_name)
        if missing:
            raise AdapterError(f"scope_csv_v1: missing required columns {sorted(missing)}")

        decisions: list[Decision] = [
            Decision(
                "sniff",
                "adapter=scope_csv_v1",
                "semicolon CSV + Time/Vm/Im header with mV/pA units (PatchClamp trace)",
                0.95,
            ),
            Decision(
                "schema",
                f"decimal_comma={sr.decimal_comma}",
                "semicolon delimiter + comma-decimal numeric pattern",
                0.99 if sr.decimal_comma else 0.5,
            ),
        ]
        domain_cols: list[Column] = []
        for c in sr.columns:
            if c.name in _DOMAIN:
                role, unit = _DOMAIN[c.name]
                domain_cols.append(Column(name=c.name, role=role, unit=unit, dtype=c.dtype, confidence=_DOMAIN_CONF))
                decisions.append(
                    Decision(
                        "schema",
                        f"column {c.name!r} -> {role} [{unit}] (domain authority)",
                        "PatchClamp trace: Time [ms]/Vm [mV]/Im [pA]",
                        _DOMAIN_CONF,
                    )
                )
            else:
                domain_cols.append(c)  # keep any unexpected extra column as inferred

        # SampleRate is harvested into raw_metadata by infer_schema_auto; surface it as a decision.
        sample_rate = sr.metadata.get("SampleRate")
        if sample_rate:
            decisions.append(
                Decision(
                    "schema",
                    f"sample_rate={sample_rate}",
                    "harvested from PatchClamp junk metadata; defines the sampling interval",
                    0.95,
                )
            )

        sr.columns = domain_cols
        sr.decisions = decisions + sr.decisions
        sr.confidence = 0.95
        extra_meta = {"_delimiter": grid.delimiter, "_table": grid.primary.name}
        return build_ingest(path, sha256, grid.container, self.id, sr, None, extra_meta, confidence=0.95)
