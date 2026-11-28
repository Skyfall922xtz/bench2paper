"""Column-role inference: well / sample / replicate / time / dose / signal /
factor / block / other, with confidence and sample-vs-replicate disambiguation.
"""
from __future__ import annotations

import re
from typing import Any

WELL_RE = re.compile(r"^[A-H]\d{1,2}$")
_NESTED_RE = re.compile(r"^[A-Za-z]+\d+[-_][A-Za-z]*\d+$")  # M3-W2 -> technical replicate
_SAMPLE_NAME = re.compile(r"(sample|subject|mouse|animal|patient|specimen|^id$|sampleid)", re.IGNORECASE)
_REP_NAME = re.compile(r"(replicate|rep\b|technical|wellid)", re.IGNORECASE)
_TIME_NAME = re.compile(r"(time|tempo|zeit|timestamp|date|hour|minute|\bt\b)", re.IGNORECASE)
_DOSE_NAME = re.compile(r"(dose|conc|concentration|amount|\bdrug\b)", re.IGNORECASE)
_FACTOR_NAME = re.compile(r"(arm|group|condition|treatment|target|gene|cohort|category|class)", re.IGNORECASE)
_BLOCK_NAME = re.compile(r"(plate|batch|block|run|session|day)", re.IGNORECASE)
_SIGNAL_NAME = re.compile(r"(abs|absorbance|signal|od|ct|vm|im|response|intensity|fluor|lum|value|reading|au)", re.IGNORECASE)
_TIME_UNITS = {"s", "ms", "min", "h", "hr", "hour", "second", "millisecond", "minute", "day", "µs", "us", "ns"}
_DOSE_UNITS = {"M", "mM", "µM", "uM", "nM", "pM", "mol/L", "mg/mL", "µg/mL"}


def _s(v: Any) -> str:
    return "" if v is None else str(v).strip()


def infer_role(name: str, values: list[Any], unit: str | None, dtype: str) -> tuple[str, float]:
    vals = [_s(v) for v in values if _s(v)]
    n = len(vals)
    well_frac = (sum(1 for v in vals if WELL_RE.match(v)) / n) if n else 0.0
    nested_frac = (sum(1 for v in vals if _NESTED_RE.match(v)) / n) if n else 0.0
    u = (unit or "").lower()

    if well_frac >= 0.9:
        return "well", round(0.9 + 0.09 * well_frac, 4)
    if _TIME_NAME.search(name) or u in _TIME_UNITS or dtype == "datetime":
        return "time", 0.9 if (_TIME_NAME.search(name) or u in _TIME_UNITS) else 0.7
    if _DOSE_NAME.search(name) or u in _DOSE_UNITS:
        return "dose", 0.9 if (_DOSE_NAME.search(name) or u in _DOSE_UNITS) else 0.7
    if nested_frac >= 0.8 or _REP_NAME.search(name):
        return "replicate", 0.85
    if _SAMPLE_NAME.search(name):
        return "sample", 0.88
    if _BLOCK_NAME.search(name):
        return "block", 0.8
    if _FACTOR_NAME.search(name):
        return "factor", 0.85
    if dtype in ("numeric", "integer") and (_SIGNAL_NAME.search(name) or u in {"dimensionless", "mv", "pa", "na"}):
        return "signal", 0.85
    if dtype in ("numeric", "integer"):
        # A numeric column with no other role is most likely a signal.
        return "signal", 0.55
    if dtype == "string" and n and len(set(vals)) <= max(2, n // 3):
        return "factor", 0.6
    return "other", 0.3


def disambiguate_sample_replicate(columns: list[tuple[str, list[Any]]]) -> dict[str, str]:
    """When two ID-like columns exist, decide which is biological vs technical.

    The column whose values repeat across the other (nested) is technical; the
    coarser grouping is biological. Returns {col_name: 'biological'|'technical'}.
    """
    id_cols = [(name, vals) for name, vals in columns if vals and sum(1 for v in vals if re.match(r"^[A-Za-z]+\d+", _s(v))) / len(vals) > 0.8]
    result: dict[str, str] = {}
    if len(id_cols) < 2:
        for name, _ in id_cols:
            result[name] = "biological"
        return result
    # The column with fewer unique values is the coarser (biological) grouping.
    id_cols.sort(key=lambda nv: len(set(_s(v) for v in nv[1])))
    result[id_cols[0][0]] = "biological"
    for name, _ in id_cols[1:]:
        result[name] = "technical"
    return result
