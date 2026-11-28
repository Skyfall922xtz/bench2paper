"""Locale-aware numeric typing, timestamp parsing, dtype inference.

Comma decimals are disambiguated using the delimiter context: a semicolon/tab/
whitespace-delimited export uses ',' as the decimal mark; a comma-delimited file
cannot (the comma is the separator). Every inference carries a confidence.
"""
from __future__ import annotations

import re
from typing import Any

_COMMA_DEC = re.compile(r"^[+-]?\d+,\d+$")
_DOT_DEC = re.compile(r"^[+-]?\d+\.\d+$")
_INT = re.compile(r"^[+-]?\d+$")


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def detect_decimal_comma(values: list[Any], delimiter: str | None = None) -> tuple[bool, float]:
    strs = [_s(v) for v in values if _s(v)]
    comma = sum(1 for s in strs if _COMMA_DEC.match(s))
    dot = sum(1 for s in strs if _DOT_DEC.match(s))
    if comma == 0:
        return False, 1.0 if dot else 0.5
    if delimiter == ",":
        return False, 0.99  # comma is the separator, not a decimal mark
    if delimiter in (";", "\t", " ", "|") and comma > 0:
        return True, round(min(0.99, 0.8 + 0.2 * comma / max(1, comma + dot)), 4)
    # No delimiter hint: majority vote.
    is_comma = comma > dot
    conf = round(max(comma, dot) / max(1, comma + dot), 4)
    return is_comma, conf


def coerce_numeric(values: list[Any], decimal_comma: bool) -> tuple[list[float | None], float]:
    out: list[float | None] = []
    ok = 0
    nonempty = 0
    for v in values:
        s = _s(v)
        if not s:
            out.append(None)
            continue
        nonempty += 1
        t = s.replace(",", ".") if decimal_comma else s
        t = t.replace(" ", "")
        try:
            out.append(float(t))
            ok += 1
        except ValueError:
            out.append(None)
    conf = round(ok / nonempty, 4) if nonempty else 0.0
    return out, conf


_DATEISH = re.compile(
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}"      # 2026-03-14
    r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"    # 03/14/2026
    r"|\d{1,2}:\d{2}"                     # 09:22
    r"|\b\d{1,2}\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+\d{1,2})",
    re.IGNORECASE,
)


def _is_datetime(values: list[str]) -> bool:
    import pandas as pd

    sample = [v for v in values if v][:20]
    if not sample:
        return False
    # Guard against dateutil's leniency: only attempt parsing when the strings
    # actually look like dates/times (otherwise IDs like "M1" false-positive).
    if not any(_DATEISH.search(v) for v in sample):
        return False
    try:
        parsed = pd.to_datetime(sample, errors="coerce", format="mixed")
        return float(parsed.notna().mean()) > 0.8
    except (ValueError, TypeError):
        return False


def infer_dtype(values: list[Any], decimal_comma: bool) -> tuple[str, float]:
    strs = [_s(v) for v in values if _s(v)]
    if not strs:
        return "string", 0.0
    nums, conf = coerce_numeric(values, decimal_comma)
    parsed = [n for n in nums if n is not None]
    if conf > 0.8 and parsed:
        if all(float(n).is_integer() for n in parsed):
            return "integer", conf
        return "numeric", conf
    if _is_datetime(strs):
        return "datetime", 0.85
    low = {s.lower() for s in strs}
    if low <= {"true", "false", "yes", "no", "0", "1"}:
        return "boolean", 0.8
    return "string", 0.9


def parse_timestamps(values: list[Any]) -> tuple[list[str | None], float]:
    import pandas as pd

    strs = [_s(v) for v in values]
    try:
        parsed = pd.to_datetime(strs, errors="coerce", format="mixed")
    except (ValueError, TypeError):
        return [None] * len(strs), 0.0
    out = [None if pd.isna(p) else p.isoformat() for p in parsed]
    nonempty = sum(1 for s in strs if s)
    ok = sum(1 for s, o in zip(strs, out) if s and o)
    return out, round(ok / nonempty, 4) if nonempty else 0.0
