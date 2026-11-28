"""Held-out validation for synthesized adapter specs.

A spec is only trusted after it parses a file the synthesizer never saw and
agrees with the example files on row count, dtypes, units, well coverage, and
required roles. Every check is reported with a detail string; parse failures
become failed checks, never crashes.
"""
from __future__ import annotations

from dataclasses import dataclass

from contracts import Ingest
from ingest import file_sha256
from ingest.containers import load_grid
from ingest.yaml_adapter import YamlAdapter
from schema.roles import WELL_RE
from schema.units import normalize_unit

_UNITLESS_ROLES = {"well", "sample", "factor"}
_ANCHOR_ROLES = {"time", "dose", "factor", "sample", "well"}


@dataclass(slots=True)
class ValidationReport:
    passed: bool
    checks: list[tuple[str, bool, str]]  # (check_name, passed, detail)
    confidence: float  # fraction of checks passed


def _parse(adapter: YamlAdapter, path: str) -> Ingest:
    return adapter.parse(load_grid(path), str(path), file_sha256(path))


def validate_spec(spec: dict, example_paths: list[str], holdout_path: str) -> ValidationReport:
    """Run checks a–e on the holdout (and examples for stability). Never raises."""
    checks: list[tuple[str, bool, str]] = []
    try:
        adapter = YamlAdapter(spec)
    except Exception as exc:
        checks.append(("spec_valid", False, f"{type(exc).__name__}: {exc}"))
        return ValidationReport(passed=False, checks=checks, confidence=0.0)

    example_ings: list[Ingest] = []
    example_errors: list[str] = []
    for p in example_paths:
        try:
            example_ings.append(_parse(adapter, p))
        except Exception as exc:
            example_errors.append(f"{p}: {type(exc).__name__}: {exc}")

    holdout_ing: Ingest | None = None
    holdout_error = ""
    try:
        holdout_ing = _parse(adapter, holdout_path)
    except Exception as exc:
        holdout_error = f"{type(exc).__name__}: {exc}"

    # Every example must parse; a spec cannot pass on a subset (issue #14).
    checks.append((
        "examples_parse",
        not example_errors,
        "; ".join(example_errors) if example_errors else f"all {len(example_ings)} example(s) parsed",
    ))

    # a. row_count: holdout within ±5% of the mean example row count.
    if holdout_ing is None:
        checks.append(("row_count", False, f"holdout parse failed: {holdout_error}"))
    elif not example_ings:
        checks.append(("row_count", False, "no example parsed: " + "; ".join(example_errors)))
    else:
        mean_n = sum(len(ing.records) for ing in example_ings) / len(example_ings)
        hn = len(holdout_ing.records)
        ok = abs(hn - mean_n) <= 0.05 * mean_n if mean_n > 0 else hn == 0
        checks.append(("row_count", ok, f"holdout={hn}, examples mean={mean_n:.2f}, tolerance=±5%"))

    # b. dtype_stability: holdout column dtypes match every example's.
    if holdout_ing is None or not example_ings:
        checks.append(("dtype_stability", False, f"missing parsed files (holdout: {holdout_error or 'ok'})"))
    else:
        h_dtypes = {c.name: c.dtype for c in holdout_ing.columns}
        mismatches: list[str] = []
        for ing in example_ings:
            e_dtypes = {c.name: c.dtype for c in ing.columns}
            if e_dtypes != h_dtypes:
                diff = {k: (e_dtypes.get(k), h_dtypes.get(k)) for k in set(e_dtypes) | set(h_dtypes) if e_dtypes.get(k) != h_dtypes.get(k)}
                mismatches.append(f"{ing.path}: {diff}")
        checks.append(("dtype_stability", not mismatches, "; ".join(mismatches) if mismatches else f"dtypes stable: {h_dtypes}"))

    # c. units_parse: every declared unit resolves via pint; null only for unitless roles.
    bad_units: list[str] = []
    for name, cs in spec.get("columns", {}).items():
        unit, role = cs.get("unit"), cs.get("role")
        if unit is None:
            if role not in _UNITLESS_ROLES:
                bad_units.append(f"{name}: null unit not allowed for role {role!r}")
        else:
            norm, _ = normalize_unit(str(unit))
            if norm is None:
                bad_units.append(f"{name}: unit {unit!r} does not parse")
    checks.append(("units_parse", not bad_units, "; ".join(bad_units) if bad_units else "all declared units resolve"))

    # d. well_coverage: ≥95% of non-empty well values match the plate regex.
    if holdout_ing is None:
        checks.append(("well_coverage", False, f"holdout parse failed: {holdout_error}"))
    else:
        well_cols = [c for c in holdout_ing.columns if c.role == "well"]
        if not well_cols:
            checks.append(("well_coverage", True, "no well-role column declared"))
        else:
            worst, details = 1.0, []
            for c in well_cols:
                vals = [r.get(c.name) for r in holdout_ing.records]
                vals = [v for v in vals if v is not None and str(v).strip()]
                frac = sum(1 for v in vals if WELL_RE.match(str(v).strip())) / len(vals) if vals else 0.0
                worst = min(worst, frac)
                details.append(f"{c.name}={frac:.2%}")
            checks.append(("well_coverage", worst >= 0.95, ", ".join(details) + " (threshold 95%)"))

    # e. required_roles: a signal plus at least one experimental anchor.
    roles = {cs.get("role") for cs in spec.get("columns", {}).values()}
    ok = "signal" in roles and bool(roles & _ANCHOR_ROLES)
    checks.append(("required_roles", ok, f"roles={sorted(r for r in roles if r)}; need signal + one of {sorted(_ANCHOR_ROLES)}"))

    passed = all(ok for _, ok, _ in checks)
    confidence = round(sum(1 for _, ok, _ in checks if ok) / len(checks), 4) if checks else 0.0
    return ValidationReport(passed=passed, checks=checks, confidence=confidence)