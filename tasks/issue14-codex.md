# Prompt — `codex` implementer (issue #14, integration/demo/CI scope)

Read `AGENTS.md` + `contracts.py` on `main` first. Fix ONLY your owned files (`api/`, `pipeline/`, `demo/`, `web/`, `Makefile`, `.github/`, `pyproject.toml`). Branch off current `main`, open a PR; PM reviews/merges. Hard rules: the demo must reproduce itself; honest cached-vs-live labeling; determinism. Reference issue #14.

## P0 — the canonical synthesized-adapter dataset cannot reproduce itself (headline Tier-3 promise)
`PYTHONIOENCODING=utf-8 python -m demo.checks e2e` completes live plate/qPCR/unknown runs, then fails at `unknown_a.txt` reproduction: `ValueError: unknown_a.txt: The archived adapter failed held-out validation.` (`pipeline/run.py:57-63`). **Preserve the validation report in the error and fix the archived adapter/data handoff** so the synthesized adapter reproduces. This is the demo's core wow — it must work end to end. Regression: `demo.checks e2e` passes including unknown reproduction.

## P0 — Windows CLI encoding breaks the documented acceptance command
`pipeline/cli.py:49-50` prints `ensure_ascii=False`; `pipeline/run.py:82-90` captures locale-decoded subprocess output. Under cp1252, valid `μM` output raises `UnicodeEncodeError` (3 integration tests fail). `PYTHONIOENCODING=utf-8` is only a workaround. **Emit ASCII-safe JSON or negotiate UTF-8 explicitly and preserve stderr.** Acceptance command must pass on Windows without the env workaround.

## P1 — reproduction honors ambient engine config over its manifest
`pipeline/bundle.py:42-43` uses `os.environ.setdefault`; an existing `BENCH2PAPER_P2_*` value overrides the recorded entry point. **Assign manifest values explicitly** (override, not setdefault). Regression test.

## P1 — raw-file figure CLI bypasses the production runner
`pipeline/cli.py:137-153` calls `ingest_file`/`analyze_ingest` directly, skipping workbook bounds, Tier-3 held-out receipts, and the outer bundle. **Delegate raw inputs to `pipeline.run.run_pipeline`.**

## Spec gaps
- `pipeline.cli stats` is a stub (only checks the package imports). Wire it to the real engine or remove the misleading command.
- CI (`.github/workflows/codex-contributions.yml:3-5`) runs only on pushes to `codex`; merged P1/P2/P3 PRs had no checks. **Make real e2e a required check on `main` and every PR** (not mocked integration).
- npm lockfile points at `registry.npmmirror.com`; plain `npm ci` fails. Regenerate against the configured registry or pin/document the npm behavior.

## Acceptance
`python -m demo.checks e2e` passes (incl. unknown-adapter reproduction) on Windows without `PYTHONIOENCODING`; `python -m pytest tests/ -q` green; CI runs real e2e on main + PRs; reproduction uses manifest entry points. Do not edit `ingest/`, `stats/`, `viz/`, `narrative/`, `contracts.py`.