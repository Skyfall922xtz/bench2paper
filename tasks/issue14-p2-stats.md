# Prompt — `p2-stats` implementer (issue #14, statistics scope)

Read `AGENTS.md` + `contracts.py` on `main` first. Fix ONLY your owned files (`stats/`, `design/`). Branch off current `main`, open a PR; PM reviews/merges. Hard rule: every corrected statistic validated against an INDEPENDENT reference (scipy/scikit-posthocs/statsmodels), never the engine's own output. Reference issue #14 (and #7).

## P0 — Wilcoxon exact CI returns reversed bounds
`stats/selector.py:187-216` (esp. line 206): `_wilcoxon_location_ci` computes `count=0` then uses negative indexing. For differences `[1,1,1,1,1,1,1,5]` it returns `(5.0, 1.0)` though the Hodges–Lehmann location is 1. **Clamp the count and validate `lower <= upper`.** Regression test vs scipy/Hodges–Lehmann including the all-tied and single-outlier cases.

## P0 — one-way eta-squared CI uses the wrong scale
`stats/selector.py:314`: `_eta_ci` is called with residual df as the scale; ordinary eta-squared requires **total N**. Verified `(0, 0.6923)` vs independent noncentral-F inversion `(0, 0.6429)`. Fix the scale for ordinary eta-squared. The two-way **partial** eta-squared call at line 351 is a different estimand — keep it explicit and correct. Regression test vs independent noncentral-F inversion for both.

## P1 — scope trace crashes after signal selection
`stats/selector.py:253-255`: with `{"signal":"Vm [mV]"}` on `scope_trace.csv`, zero-factor time-series data falls through to the ANOVA family and raises `StopIteration`. Return a supported trace analysis OR a **targeted unsupported-design error**, never an iterator exception. Regression test.

## Acceptance
`python -m pytest tests/ -q` green; `python -m stats.selftest` 60/60 (update goldens only where they froze buggy values, with documented reference methods); canonical plate flip unchanged (naive ~0.00725 / honest ~0.202). New reference-validated tests for Wilcoxon CI, eta-squared CI, and the scope path. Do not edit `ingest/`, `viz/`, `narrative/`, `api/`, `contracts.py`.