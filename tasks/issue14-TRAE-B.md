# Prompt — `TRAE-B` implementer (issue #14, narrative/viz/compliance scope)

Read `AGENTS.md` + `contracts.py` on `main` first. Fix ONLY your owned files (`narrative/`, `viz/`, `prov/`, `qc/compliance.py`, `pipeline/figure.py`). Branch off current `main`, open a PR; PM reviews/merges. Hard rule: honest numbers — manuscript text must state true biological n and real assumption outcomes; no LLM in the number path. Reference issue #14.

NOTE: the 4PL `EC50=statistic / R²=effect_size` mislabel was already hotfixed by PM (commit `314c78a`, reads `dose_fit.ec50/r2`). Do not revert it; build on it.

## P0 — manuscript states false biological sample sizes and assumption outcomes
`narrative/templates.py:50-75,86-110` uses `stats.n_used` as the replicate count and treats every truthy assumption value as "satisfied". The canonical plate has 24 wells but **6 mice / 3 per arm**; methods currently say `n = 24 biological replicates` and captions `n = 24 ... per group`. Numeric `shapiro_p`/`icc` values are printed as "satisfied".
- Derive n from `Design.replication` (`n_bio`, `n_tech`) and the group payloads (`stats.groups[*].n`), NOT `n_used`.
- Render boolean assumption outcomes separately from numeric p-values (e.g. "Shapiro–Wilk p=0.31, normality not rejected" vs a bare "satisfied").
Regression test on the canonical plate asserting `n = 6` (or 3 per arm) and correct assumption rendering.

## P0 — nullable statistics crash paper generation
`narrative/templates.py:131-135` compares `stats.p < 0.05` and formats `stats.effect_size` unconditionally; the canonical contract permits both to be `None` → `TypeError`. Guard `None` for `p`, `effect_size`, `ci`, `df` everywhere they are compared/formatted. Regression test with `p=None`, `effect_size=None`.

## P1 — compliance can certify the wrong artifact
`qc/compliance.py:148-164` accepts any parenthesized y-label as a unit and any error substring in a caption; `viz/export.py:46-66` tight-crops output while `qc/compliance.py:174-177` audits the uncropped canvas (a Nature PNG measured 79.71 mm while compliance reported 89 mm). **Audit the actual exported artifact** (post-crop dimensions), and tighten unit/error-bar detection. Regression test measuring the exported PNG width.

## Spec gaps
- `viz/renderers.py:302-310`: the production box figure omits the pseudo-replication flip annotation because it requires `stats.comparisons`, but canonical mixed results use `stats.alt` with no comparisons. Render the naive-vs-honest flip from `stats.alt`.
- `pipeline/figure.py:97-100`: the `--fixture demo` path routes through `tests/fixtures/stats_fixture.py` (a second statistics engine giving naive/honest 0.00709/0.271 vs canonical 0.00725/0.202). Keep computed renderer fixtures **test-only**; the demo must use the canonical P2 engine.
- Multi-source manifests record only the first dataset's design/stats; record all.

## Acceptance
`python -m pytest tests/ -q` green; canonical plate methods state true n and assumption outcomes; nullable stats do not crash; compliance measures the exported artifact; box figure shows the flip. Do not edit `ingest/`, `stats/`, `api/`, `contracts.py`.