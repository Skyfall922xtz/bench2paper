# Prompt — `p1-ingest` implementer (issue #14, ingest/schema scope)

Read `AGENTS.md` + `contracts.py` on `main` first. Fix ONLY your owned files (`ingest/`, `schema/`). Branch off current `main`, open a PR; PM reviews/merges. Hard rules: honest numbers, fail loudly, determinism, no contract fork. Reference issue #14.

## P1 — holdout isolation is caller-enforceable only (security)
`ingest/synthesizer.py:114-118,143-148` accepts the SAME path as example and holdout; a mocked-LLM probe sent holdout content into the prompt. Require **exactly two distinct examples plus a holdout distinct by resolved path AND SHA-256** before cache lookup or prompt construction. Reject otherwise with a clear error. Add a regression test proving same-example/holdout is rejected and holdout bytes never reach the prompt.

## P1 — validation passes when an example cannot be parsed
`ingest/validator.py:43-67,117-119` computes statistics only from successfully parsed examples; renaming `signal_au` in one example still yielded `passed=True`. Add an **all-examples-parse** check that fails the report if any example fails to parse. Regression test.

## P1 — ingestion silently corrupts/loses data
- `ingest/adapters/plate_softmax.py:99-105,153-183`: stacking sheets without dtype validation — 34 `Abs 450` cells set to `"bad"` still yield a column declared `numeric`. Validate/coerce signal cells; fail or flag non-numeric.
- `schema/inference.py:47-52,74,107`: duplicate normalized headers collapse into one record key (two `Sample` columns → 5 Columns but 4 record keys). Detect duplicate headers; disambiguate or fail loudly.
- `schema/metadata.py:85-90` + `schema/inference.py:121-131`: headerless `1\n2\n3\n4\n` loses the first observation and emits no clarification. Preserve all rows or emit a targeted question.
- `schema/units.py:90-117` + `schema/inference.py:88-94`: `Time=[0,12]` silently assigned minutes at component confidence 0.4 but aggregated to column confidence 0.83. Do not let a low-confidence unit inference inflate column confidence; surface the targeted question.

## Spec — synthesized adapters not discovered by normal ingestion
`ingest/registry.py:39-51` loads only the four built-ins; validated YAML is used only after explicit synthesis or the canonical filename/hash special case. Add **configurable cache discovery + revalidation** so a drop-and-run loads previously validated adapters.

## Minor
Equal-score delimiters resolve by candidate order with confidence 1.0 (`ingest/sniffer.py`). Make ties deterministic and reflect ambiguity in confidence.

## Acceptance
`python -m pytest tests/ -q` green; new regression tests for holdout isolation, all-examples-parse, dtype/duplicate/headerless integrity; canonical fixtures still ingest correctly; `python -m stats.selftest` 60/60. Do not edit `stats/`, `viz/`, `narrative/`, `api/`, `contracts.py`.