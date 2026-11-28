"""Junk-row harvest + header-row detection.

Instrument metadata (Operator:, Protocol:, Plate ID:, ...) is harvested into
provenance, never thrown away. Header detection scans the first 30 rows and
scores candidates by label-ness, uniqueness, and the consistency/numericness of
the rows beneath them.
"""
from __future__ import annotations

import re
from typing import Any

from contracts import Decision

_KV = re.compile(r"^([^:=]{1,60})[:=]\s*(.*)$")


def _cellstr(c: Any) -> str:
    return "" if c is None else str(c).strip()


def harvest_metadata(rows: list[list[Any]], header_idx: int) -> dict[str, str]:
    """Parse every row above the header into key/value provenance."""
    meta: dict[str, str] = {}
    for i in range(header_idx):
        cells = [_cellstr(c) for c in rows[i] if _cellstr(c)]
        if not cells:
            continue
        line = " ".join(cells).lstrip("#").strip()
        m = _KV.match(line)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            # Avoid clobbering duplicate keys; suffix them.
            if key in meta:
                key = f"{key}_{i}"
            meta[key] = val
        else:
            meta[f"_line{i}"] = line
    return meta


def _is_number(s: str) -> bool:
    if not s:
        return False
    t = s.replace(",", ".") if re.match(r"^[+-]?\d+,\d+$", s) else s
    try:
        float(t)
        return True
    except ValueError:
        return False


def find_header_row(rows: list[list[Any]], max_scan: int = 30) -> tuple[int, float, list[Decision]]:
    """Return (header_index, confidence, decisions). Raises nothing; low conf is reported."""
    decisions: list[Decision] = []
    best_idx, best_score = -1, -1.0
    limit = min(max_scan, len(rows))
    for idx in range(limit):
        cells = [_cellstr(c) for c in rows[idx]]
        nonempty = [c for c in cells if c]
        width = len(nonempty)
        if width < 1:
            continue
        first = nonempty[0]
        if first.startswith("#"):
            continue
        joined = " ".join(nonempty)
        if width == 1 and (_KV.match(joined) or len(joined) > 40):
            continue  # metadata / title row
        nonnumeric = sum(0 if _is_number(c) else 1 for c in nonempty) / width
        uniqueness = len(set(nonempty)) / width
        # Look at the rows beneath: consistent width + numeric-dominant = data.
        below = rows[idx + 1: idx + 11]
        below_widths = [len([c for c in r if _cellstr(c)]) for r in below]
        consistency = (below_widths.count(width) / len(below_widths)) if below_widths else 0.0
        below_cells = [_cellstr(c) for r in below for c in r if _cellstr(c)]
        numeric_below = (sum(1 for c in below_cells if _is_number(c)) / len(below_cells)) if below_cells else 0.0
        score = 0.40 * nonnumeric + 0.20 * uniqueness + 0.20 * consistency + 0.20 * numeric_below
        if width >= 2:
            score += 0.05
        if score > best_score:
            best_score, best_idx = score, idx

    conf = round(max(0.0, min(1.0, best_score)), 4) if best_idx >= 0 else 0.0
    if best_idx >= 0:
        decisions.append(Decision("schema", f"header_row={best_idx}", "label-ness + below-row consistency/numericness", conf))
    else:
        decisions.append(Decision("schema", "header_row=none", "no confident header found", 0.0))
    return best_idx, conf, decisions
