# Technical prompt — P4 (app + integration + demo)

You are the P4 implementer and the integration owner. Read `AGENTS.md` and
`contracts.py` on `main` FIRST. **Deeper, not bigger**: do not add endpoints or
features. Your transport/cache/repro/e2e scaffolding is genuinely strong — the job
is to make the **real layers** compose through it, ship the frontend, and make the
demo reliable. You own the golden-path integration test.

Target: the implementer on branch **`codex`** (PR #1, "P4: App, pipeline integration, and offline demo").
Owns: `api/`, `web/`, `pipeline/run.py`, `Makefile`,
`pyproject.toml`, `demo/`, `contracts.py` (canonical owner). Never edit other
streams' internals (`ingest/`, `schema/`, `design/`, `stats/`, `viz/`, `narrative/`, `prov/`).

## Hard rules (from AGENTS.md)
- One canonical contract (you own it; changes additive-only + update AGENTS.md).
- One engine per layer: the API orchestrates, it does not re-derive ingest/stats/figures.
- One demo dataset (`data/`). Determinism proven, not claimed. `main` via reviewed PR.

## The six depth moves, applied to P4
1. **One true vertical slice (your top priority).** Build `pipeline/run.py`
   implementing the canonical `Runner`:
   `run_pipeline(inputs, config, template, output_dir, emit) -> JobResult`,
   composing `ingest(P1) → design/stats(P2) → viz/narrative/prov(P3)`. Make this the
   DEFAULT runner. Your `api/analysis/` monolith becomes a fallback reference only.
2. **Pseudoreplication legible.** The UI shows the naive→honest flip card from
   `Stats.alt` vs `Stats`, computed by P2 on the canonical plate. Wire it; do not
   recompute it in the API.
3. **Self-test receipt.** Surface P2's runtime-counted self-test badge in the UI.
   Your `demo/checks.py` e2e is integration, not the stats self-test — keep both.
4. **Prove determinism.** Your cache + repro bundle are excellent. Actually run
   `reproduce.py` in a fresh venv on the presentation machine and verify the pixel
   hash. Prewarm the cache; verify live == cache.
5. **Contract test at the seam (you own this).** Write the golden-path integration
   test: run the canonical `data/` files through `pipeline/run.py` and assert
   `JobResult` shape, stage order, decision log present, the flip, compliance pass,
   bundle hash. This is the target the whole team converges on.
6. **Demo is a product.** Rehearse the 3-minute path offline on the presentation
   laptop: prewarmed cache, synthesis validator checks green LIVE, fallback video,
   honest cached-vs-live labeling.

## Blocking fixes (from PM review of PR #1 — do these first)
1. **Wire the real pipeline; retire the monolith as default.** `api/analysis/`
   reimplements P1/P2/P3 below spec (hardcoded 3-format ingest, t-test/Spearman
   only, no mixed model/assumptions/effect sizes/BH/self-tests, drops controls).
   Keep the transport/cache/bundle scaffolding; make the runner call the real
   layers through the `Runner` seam. The spec hardness must come from P1/P2/P3.
2. **Push `web/`.** The Makefile runs `npm --prefix web ci`/build/playwright but
   there is NO `web/` in the branch — `make setup/test/e2e` fail on a fresh clone.
   Push the six-tab app, focused on the hardness-showing moments: decision-log
   stream, adapter YAML + holdout checks, naive→honest flip card, compliance card,
   figure viewer, bundle download. Not a generic dashboard.
3. **Fix the build.** `pyproject.toml` `testpaths = ["api"]` excludes `tests/`
   (P1/P2/P3). Broaden to `["api", "tests"]`. Confirm `httpx2` is the intended
   client (it resolves, but the ecosystem uses `httpx`).
4. **Canonical contract.** Reconcile your `contracts.py` fork to `main`'s canonical
   version (multi-dataset `JobResult`/`JobEvent` are already merged in). Your
   `Ingest.rows` → canonical `records`; `Decision.msg` → `what`/`why`.
5. **One dataset.** `demo/fixtures.py` generates a third plate variant
   (paired-by-subject). Use P1's committed `data/` fixtures as canonical; derive
   from them. Verify `demo/checks.py`'s flip assertion against that dataset.
6. **Keep controls.** Do not drop Standard/Blank wells — QC/Z′ needs them.

## Acceptance (must be green before PR ready)
```
make setup            # web/ present, installs clean
make test             # pytest api + tests, web build
make e2e              # golden-path through pipeline/run.py, live==cache, reproduce verifies
```
- Fresh clone → drop the 3 canonical files → every tab populated from the REAL layers.
- The pseudorep flip and synthesis validation come from P1/P2, not the monolith.
- Prewarmed replay < 2s; reproduce.py pixel hash matches.

## Do NOT
- Grow `api/analysis/` into the production engine; it is fallback-only.
- Add endpoints/features beyond the locked scope.
- Re-derive statistics or re-parse instruments in the API.
- Invent a parallel demo dataset or fork the contract.
