"""Schema inference orchestrator: rows -> typed Columns + tidy table + decisions.

This is the Tier-2 brain shared by the generic adapter and (as a fallback) the
typed adapters. Every inference is confidence-scored; anything below threshold
emits a single targeted question in the decision log instead of guessing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from contracts import Column, Decision
from . import metadata as md
from . import roles, typing, units

QUESTION_THRESHOLD = 0.6


def frame_to_records(df: pd.DataFrame) -> list[dict]:
    """Boundary helper: internal DataFrame -> JSON-safe records for the contract.

    The shared contract never carries a DataFrame; consumers may rebuild one.
    NaN -> None, numpy scalars -> python scalars.
    """
    obj = df.astype(object)
    obj = obj.where(obj.notna(), None)
    return [
        {k: (v.item() if hasattr(v, "item") and not isinstance(v, (str, bytes)) else v) for k, v in row.items()}
        for row in obj.to_dict(orient="records")
    ]


@dataclass(slots=True)
class SchemaResult:
    columns: list[Column]
    table: pd.DataFrame
    decisions: list[Decision]
    decimal_comma: bool
    header_idx: int
    metadata: dict[str, str]
    confidence: float
    unit_meta: dict[str, dict] = field(default_factory=dict)


def _headers(row: list[Any]) -> list[str]:
    out = []
    seen: dict[str, int] = {}
    for i, c in enumerate(row):
        s = "" if c is None else str(c).strip()
        s = s or f"col{i}"
        # Disambiguate duplicate headers so no column/record key collapses (issue #14).
        if s in seen:
            seen[s] += 1
            s = f"{s}_{seen[s]}"
        else:
            seen[s] = 0
        out.append(s)
    return out


def infer_schema(
    rows: list[list[Any]],
    header_idx: int,
    delimiter: str | None = None,
    metadata: dict[str, str] | None = None,
) -> SchemaResult:
    headers = _headers(rows[header_idx])
    data = rows[header_idx + 1:]
    ncols = len(headers)
    col_values: list[list[Any]] = [[(r[i] if i < len(r) else None) for r in data] for i in range(ncols)]

    flat = [v for cv in col_values for v in cv]
    decimal_comma, dc_conf = typing.detect_decimal_comma(flat, delimiter)

    columns: list[Column] = []
    decisions: list[Decision] = [
        Decision("schema", f"decimal_comma={decimal_comma}", "delimiter context + numeric pattern vote", dc_conf)
    ]
    unit_meta: dict[str, dict] = {}
    table_data: dict[str, list] = {}

    for name, values in zip(headers, col_values):
        dtype, dtype_conf = typing.infer_dtype(values, decimal_comma)
        unit, unit_conf, umeta = units.extract_unit(name)
        role, role_conf = roles.infer_role(name, values, unit, dtype)
        if unit is None:
            iunit, iconf = units.infer_unit_from_magnitude(values, role)
            if iunit:
                unit, unit_conf = iunit, iconf
                role, role_conf = roles.infer_role(name, values, unit, dtype)
                if iconf < QUESTION_THRESHOLD:
                    decisions.append(Decision(
                        "schema", f"ask: confirm unit of column {name!r}",
                        f"unit {iunit!r} inferred from magnitude at confidence {iconf}, not explicit in header", iconf,
                    ))
        if umeta:
            unit_meta[name] = umeta

        unitless_role = role in {"well", "sample", "replicate", "factor", "block"}
        effective_unit_conf = 1.0 if (unit is None and unitless_role) else max(unit_conf, 0.4)
        col_conf = round(0.5 * role_conf + 0.3 * dtype_conf + 0.2 * effective_unit_conf, 4)
        columns.append(Column(name=name, role=role, unit=unit, dtype=dtype, confidence=col_conf))
        decisions.append(Decision("schema", f"column {name!r} -> {role} [{unit or '-'}] ({dtype})", "name/unit/dtype/value-pattern inference", col_conf))
        if col_conf < QUESTION_THRESHOLD:
            decisions.append(Decision("schema", f"ask: confirm role/unit of column {name!r}", f"confidence {col_conf} below {QUESTION_THRESHOLD}; one targeted question", col_conf))

        if dtype in ("numeric", "integer"):
            nums, _ = typing.coerce_numeric(values, decimal_comma)
            table_data[name] = nums
        elif dtype == "datetime":
            ts, _ = typing.parse_timestamps(values)
            table_data[name] = ts
        elif dtype == "boolean":
            table_data[name] = [None if v is None or str(v).strip() == "" else str(v).strip().lower() in {"true", "yes", "1"} for v in values]
        else:
            table_data[name] = [None if v is None else str(v).strip() for v in values]

    table = pd.DataFrame(table_data)
    confidence = round(sum(c.confidence for c in columns) / len(columns), 4) if columns else 0.0
    return SchemaResult(
        columns=columns,
        table=table,
        decisions=decisions,
        decimal_comma=decimal_comma,
        header_idx=header_idx,
        metadata=metadata or {},
        confidence=confidence,
        unit_meta=unit_meta,
    )


def infer_schema_auto(rows: list[list[Any]], delimiter: str | None = None) -> SchemaResult:
    """Locate the header, harvest metadata, then infer the schema."""
    header_idx, hconf, hdec = md.find_header_row(rows)
    if header_idx < 0:
        from ingest.errors import HeaderNotFound

        raise HeaderNotFound("no confident header row in first 30 rows")
    meta = md.harvest_metadata(rows, header_idx)
    result = infer_schema(rows, header_idx, delimiter, meta)
    result.decisions = hdec + result.decisions
    return result
