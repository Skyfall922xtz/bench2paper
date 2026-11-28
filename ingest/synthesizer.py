"""Tier-3 adapter synthesis: propose -> held-out validate -> register, cached.

The LLM (temperature 0, YAML only) sees ONLY the example files — never the
holdout. A deterministic structural fallback derived from generic inference is
always available. A spec is written to adapters/synthesized/{key}.yaml and
registered only after it passes held-out validation; a cache hit re-validates
before reuse so a stale spec can never silently ship.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from contracts import Decision
from ingest import file_sha256
from ingest.containers import RawGrid, load_grid
from ingest.errors import SynthesisError
from ingest.llm import chat_yaml, llm_available
from ingest.registry import AdapterRegistry, default_registry
from ingest.validator import ValidationReport, validate_spec
from ingest.yaml_adapter import YamlAdapter, dump_yaml, spec_from_yaml
from schema.inference import SchemaResult, infer_schema_auto

_CACHE_DIR = Path("adapters") / "synthesized"

_SYSTEM = (
    "You synthesize data-format adapters for a scientific ingest pipeline. "
    "Output ONLY a YAML adapter spec with keys adapter,container,skip_rows,header_row,decimal,columns "
    "mapping each column to role+unit; roles in signal,time,dose,well,sample,replicate,factor,block,other. "
    "container is one of csv,tsv,xlsx,json. skip_rows is the number of leading metadata rows; "
    "header_row is the 0-based index of the header row in the original rows. decimal is '.' or ','. "
    "columns maps each header name exactly as written to {role: <role>, unit: <pint symbol or null>}; "
    "unit may be null only for unitless well/sample/factor columns. Optional keys: delimiter, plate_map. "
    "adapter is a short snake_case id. No prose, no markdown fences — raw YAML only."
)


@dataclass(slots=True)
class SynthesisResult:
    spec: dict
    yaml_path: str
    adapter_id: str
    report: ValidationReport
    attempts: int
    source: str  # "llm" | "structural" | "cache"
    decisions: list[Decision]


def _cache_key(example_paths: list[str]) -> str:
    joined = "".join(file_sha256(p) for p in example_paths)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def _example_context(example_paths: list[str]) -> tuple[list[str], list[str], list[tuple[RawGrid, SchemaResult]]]:
    """Raw head (~40 lines) + generic-inference summary per example. Holdout never read here."""
    blocks: list[str] = []
    summaries: list[str] = []
    inferred: list[tuple[RawGrid, SchemaResult]] = []
    for p in example_paths:
        grid = load_grid(p)
        sr = infer_schema_auto(grid.primary.rows, grid.delimiter)
        inferred.append((grid, sr))
        head = "\n".join(Path(p).read_text(encoding=grid.encoding, errors="replace").splitlines()[:40])
        blocks.append(f"--- EXAMPLE FILE: {p} (first 40 lines) ---\n{head}")
        cols = "; ".join(f"{c.name}: role={c.role}, unit={c.unit or 'null'}, dtype={c.dtype}" for c in sr.columns)
        summaries.append(
            f"{p}: container={grid.container}, delimiter={grid.delimiter!r}, header_row={sr.header_idx}, "
            f"decimal_comma={sr.decimal_comma}, data_rows={len(sr.table)}; columns: {cols}"
        )
    return blocks, summaries, inferred


def _user_prompt(blocks: list[str], summaries: list[str], failed_spec: dict | None = None, feedback: list[str] | None = None) -> str:
    parts = ["Example files (raw text):", *blocks, "", "Generic-inference summary of the examples:", *summaries]
    if feedback:
        parts += ["", "Your previous proposal:", dump_yaml(failed_spec or {}), "It FAILED held-out validation. Failed checks:", *feedback, "", "Output a corrected YAML adapter spec."]
    else:
        parts += ["", "Output the YAML adapter spec that parses these files."]
    return "\n".join(parts)


def _structural_spec(key: str, grid: RawGrid, sr: SchemaResult) -> dict:
    return {
        "adapter": f"synth_{key[:8]}",
        "container": grid.container,
        "skip_rows": sr.header_idx,
        "header_row": sr.header_idx,
        "decimal": "," if sr.decimal_comma else ".",
        "delimiter": grid.delimiter,
        "columns": {c.name: {"role": c.role, "unit": c.unit} for c in sr.columns},
    }


def _llm_spec(key: str, user: str) -> dict:
    spec = spec_from_yaml(chat_yaml(_SYSTEM, user))
    if not spec["adapter"].startswith("synth_"):
        # Keep synthesized ids namespaced so they can never clobber a typed adapter.
        spec["adapter"] = f"synth_{key[:8]}"
    return spec


def synthesize_adapter(
    example_paths: list[str],
    holdout_path: str,
    registry: AdapterRegistry | None = None,
    max_retries: int = 3,
) -> SynthesisResult:
    """Propose a spec, prove it on the holdout, then cache + register it.

    Raises SynthesisError (with the last ValidationReport attached) when the
    retry budget is exhausted. The holdout content is never sent to the LLM.
    """
    if not example_paths:
        raise SynthesisError("synthesize_adapter needs at least one example file")
    # Holdout isolation (issue #14): require >=2 distinct examples and a holdout
    # distinct by resolved path AND content hash, so holdout bytes can never leak
    # into the LLM prompt or be accepted as a training example.
    resolved = [Path(p).resolve() for p in example_paths]
    holdout_resolved = Path(holdout_path).resolve()
    if len(set(resolved)) < 2:
        raise SynthesisError("synthesize_adapter needs at least two distinct example files")
    if holdout_resolved in resolved:
        raise SynthesisError("holdout must be distinct from the examples (identical path)")
    if file_sha256(holdout_path) in {file_sha256(p) for p in example_paths}:
        raise SynthesisError("holdout must be distinct from the examples (identical content)")
    decisions: list[Decision] = []
    key = _cache_key(example_paths)
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    gitkeep = _CACHE_DIR / ".gitkeep"
    if not gitkeep.exists():
        gitkeep.touch()
    yaml_path = _CACHE_DIR / f"{key}.yaml"
    reg = registry if registry is not None else default_registry()
    decisions.append(Decision("sniff", f"cache_key={key[:12]}", "sha256 of concatenated example file hashes", 1.0))

    # Cache: reuse a previously validated spec, but re-validate before trusting it.
    if yaml_path.exists():
        report: ValidationReport | None = None
        try:
            cached = spec_from_yaml(yaml_path.read_text(encoding="utf-8"))
            report = validate_spec(cached, example_paths, holdout_path)
        except Exception as exc:
            decisions.append(Decision("sniff", "cache unreadable", f"{type(exc).__name__}: {exc}; re-synthesizing", 0.0))
        if report is not None and report.passed:
            reg.register(YamlAdapter(cached))
            decisions.append(Decision("sniff", "source=cache", f"reused validated spec {yaml_path}", report.confidence))
            return SynthesisResult(cached, str(yaml_path), cached["adapter"], report, 1, "cache", decisions)
        if report is not None:
            failed = "; ".join(f"{n}: {d}" for n, ok, d in report.checks if not ok)
            decisions.append(Decision("sniff", "cache stale", f"cached spec failed re-validation ({failed}); re-synthesizing", report.confidence))

    # Proposal: LLM when configured; deterministic structural fallback otherwise.
    blocks, summaries, inferred = _example_context(example_paths)
    spec: dict | None = None
    source = "structural"
    if llm_available():
        try:
            spec = _llm_spec(key, _user_prompt(blocks, summaries))
            source = "llm"
            decisions.append(Decision("sniff", "source=llm", "YAML spec proposed by LLM (temperature 0, examples only)", 0.7))
        except Exception as exc:
            decisions.append(Decision("sniff", "llm proposal failed", f"{type(exc).__name__}: {exc}; falling back to structural inference", 0.0))
    if spec is None:
        grid, sr = inferred[0]
        spec = _structural_spec(key, grid, sr)
        source = "structural"
        decisions.append(Decision("sniff", "source=structural", "spec derived from generic schema inference on the examples", sr.confidence))

    # Validate on the holdout; the LLM path retries with the failed checks appended.
    attempts = 0
    report = None
    while attempts < max_retries:
        attempts += 1
        report = validate_spec(spec, example_paths, holdout_path)
        n_ok = sum(1 for _, ok, _ in report.checks if ok)
        decisions.append(Decision("sniff", f"held-out validation attempt {attempts}", f"{n_ok}/{len(report.checks)} checks passed (source={source})", report.confidence))
        if report.passed:
            break
        if source == "structural" or attempts >= max_retries:
            break  # structural retry is deterministic — same spec, same result
        feedback = [f"- {n}: {d}" for n, ok, d in report.checks if not ok]
        try:
            spec = _llm_spec(key, _user_prompt(blocks, summaries, failed_spec=spec, feedback=feedback))
        except Exception as exc:
            decisions.append(Decision("sniff", "llm retry failed", f"{type(exc).__name__}: {exc}; falling back to structural inference", 0.0))
            grid, sr = inferred[0]
            spec = _structural_spec(key, grid, sr)
            source = "structural"

    if report is None or not report.passed:
        detail = "; ".join(f"{n}: {d}" for n, ok, d in report.checks if not ok) if report else "no validation ran"
        exc = SynthesisError(f"adapter synthesis exhausted {attempts} attempt(s); last report: {detail}")
        exc.report = report  # type: ignore[attr-defined]
        raise exc

    yaml_path.write_text(dump_yaml(spec), encoding="utf-8")
    reg.register(YamlAdapter(spec))
    decisions.append(Decision("sniff", f"registered adapter={spec['adapter']}", f"passed held-out validation; spec cached at {yaml_path}", report.confidence))
    return SynthesisResult(spec, str(yaml_path), spec["adapter"], report, attempts, source, decisions)