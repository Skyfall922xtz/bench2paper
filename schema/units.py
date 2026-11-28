"""Unit extraction (pint) + magnitude/instrument-prior inference.

Explicit units are parsed from headers (``Time [h]``, ``Vm [mV]``, ``conc_uM``,
``Abs 450``). Wavelengths in parentheses are captured as metadata, not units.
When no unit is present we infer from magnitude + role priors at low confidence
and flag for a single targeted user question rather than guessing silently.
"""
from __future__ import annotations

import re
from typing import Any

import pint

_UREG = pint.UnitRegistry()
_UREG.define("arbitrary_unit = [] = au = arb")

# Tokens pint does not know natively -> dimensionless signal units.
_ALIASES = {
    "au": "dimensionless", "a.u.": "dimensionless", "arb": "dimensionless",
    "abs": "dimensionless", "absorbance": "dimensionless", "od": "dimensionless",
    "rfu": "dimensionless", "rlu": "dimensionless", "ct": "dimensionless",
    "signal": "dimensionless", "response": "dimensionless",
}
_BRACKET = re.compile(r"\[([^\]]+)\]")
_PAREN = re.compile(r"\(([^)]+)\)")
_WAVELENGTH = re.compile(r"^(\d+(?:\.\d+)?)\s*nm$", re.IGNORECASE)
_ABS_NAME = re.compile(r"^(abs|absorbance|od|optical\s*density)\b", re.IGNORECASE)


def normalize_unit(token: str) -> tuple[str | None, float]:
    """Return (canonical short unit symbol, confidence) for a raw token."""
    t = token.strip().strip("~").strip()
    if not t:
        return None, 0.0
    low = t.lower()
    if low in _ALIASES:
        return _ALIASES[low], 0.9
    try:
        unit = _UREG.parse_units(t)
        sym = format(unit, "~")
        return (sym or str(unit)), 0.95
    except (pint.UndefinedUnitError, pint.DimensionalityError, ValueError, AttributeError):
        return None, 0.0


def extract_unit(header: str) -> tuple[str | None, float, dict[str, Any]]:
    """Extract a unit from a column header. Returns (unit, confidence, meta)."""
    h = header.strip()
    meta: dict[str, Any] = {}

    m = _BRACKET.search(h)
    if m:
        unit, conf = normalize_unit(m.group(1))
        if unit:
            return unit, conf, meta

    m = _PAREN.search(h)
    if m:
        inner = m.group(1).strip()
        wl = _WAVELENGTH.match(inner)
        if wl:
            meta["wavelength_nm"] = float(wl.group(1))
            return "dimensionless", 0.9, meta
        unit, conf = normalize_unit(inner)
        if unit:
            return unit, conf, meta

    if "_" in h:
        suffix = h.rsplit("_", 1)[-1]
        unit, conf = normalize_unit(suffix)
        if unit:
            return unit, conf, meta

    if _ABS_NAME.match(h):
        wl = re.search(r"(\d{3})\s*(nm)?", h)
        if wl:
            meta["wavelength_nm"] = float(wl.group(1))
        return "dimensionless", 0.85, meta

    # Bare trailing unit word, e.g. "Time ms" or "Vm mV".
    tail = h.split()[-1] if h.split() else ""
    unit, conf = normalize_unit(tail)
    if unit and conf >= 0.9:
        return unit, conf * 0.9, meta

    return None, 0.0, meta


def infer_unit_from_magnitude(values: list[Any], role: str) -> tuple[str | None, float]:
    """Low-confidence priors when a header carries no unit."""
    nums = []
    for v in values:
        try:
            nums.append(float(str(v).replace(",", ".")))
        except (ValueError, TypeError):
            continue
    if not nums:
        return None, 0.0
    lo, hi = min(nums), max(nums)
    if role == "time":
        if 0 <= lo and hi <= 60:
            return "min", 0.4
        if 0 <= lo and hi <= 24:
            return "h", 0.45
        return "s", 0.35
    if role == "dose":
        if hi <= 1000:
            return "µM", 0.4
        return "mM", 0.3
    if role == "signal":
        if 0 <= lo and hi <= 4:
            return "dimensionless", 0.5  # absorbance-like
        if -200 <= lo and hi <= 200:
            return "mV", 0.35
        return "dimensionless", 0.3
    return None, 0.0


def convertible(a: str, b: str) -> bool:
    """Dimensional compatibility check used by the integrity layer."""
    try:
        ua = _UREG.parse_units(a)
        ub = _UREG.parse_units(b)
        return ua.dimensionality == ub.dimensionality
    except (pint.UndefinedUnitError, ValueError, AttributeError):
        return False


def convert(value: float, src: str, dst: str) -> float:
    return float(_UREG.Quantity(value, src).to(dst).magnitude)
