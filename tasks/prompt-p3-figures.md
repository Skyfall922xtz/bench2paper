# Technical prompt — P3 (figures + paper + bundle)

You are the P3 implementer. Read `AGENTS.md` and `contracts.py` on `main` FIRST.
**Deeper, not bigger**: do not add journals, chart types, or panels. Finish the
figure engine you own, make it deterministic and thread-safe, render from the
canonical `Stats` payloads, and prove reproducibility. Your `viz/themes.py` and
computed `stats_fixture.py` are excellent — build on them, do not duplicate P4.

Target: the implementer on branch **`TRAE-B`** (PR #2, "P3: figure engine + paper + bundle").
Owns: `viz/`, `narrative/`, `prov/`, `qc/compliance.py`,
`tests/test_viz.py`. Never edit `ingest/`, `design/`, `stats/`, `api/`, `web/`, `contracts.py`.

## Hard rules (from AGENTS.md)
- One canonical contract. Render from `Stats` plotting payloads — never re-derive statistics.
- LLM never touches a number. Narrative is template + injected computed values.
- Determinism: fixed `svg.hashsalt`, `pdf.fonttype 42`, `Date=None`; verify by
  **rendered-pixel hash**, not file bytes.
- One demo dataset (`data/`). One figure engine (yours). `main` via reviewed PR.

## The six depth moves, applied to P3
1. **One true vertical slice.** `viz` renders a canonical `Figure` from a canonical
   `Stats` produced by P2 on `data/plate_run_07.xlsx`. `pipeline/run.py` calls you.
2. **Pseudoreplication legible.** Render the naive-vs-honest comparison and the
   significance brackets with exact p from `Stats`/`Stats.alt`/`comparisons`.
3. **Self-test receipt.** Your tests assert deterministic output (pixel hash stable
   across two renders) and compliance pass on the canonical figure.
4. **Prove determinism.** `prov/` emits `reproduce.py` + pinned transitive reqs +
   input hashes + decision log + figure pixel hashes. Run it in a fresh venv and
   verify the pixel hash matches. This is the reviewer-proof receipt.
5. **Contract test at the seam.** Build `Figure`/`Report`/`Bundle` from canonical
   `Stats`/`Design`; round-trip through `contracts.to_json/from_dict`.
6. **Hardness visible.** The compliance card (artist inspection + Machado
   colorblind sim) and the methods paragraph with embedded stats are what judges
   see. Make them correct and complete.

## Blocking fixes (from PM review of PR #2 — do these first)
1. **Stop duplicating P4.** P4's `api/analysis/figure|report|bundle.py` already
   renders. Decision (AGENTS.md §8): **you own the engine**; P4's runner calls you.
   Coordinate so there is ONE engine. Your `viz/themes.py` is the shared theme module.
2. **Finish the unchecked scope.** PR #2 delivered only themes + fixtures. Land:
   - Four renderers: line+SEM band, box+overlaid points, z-score heatmap, 4PL with
     delta-method CI band (use `FourPL.cov`).
   - Deterministic exports: PNG/SVG/PDF/TIFF (600 dpi, LZW).
   - Compliance: inspect artists (min font pt, axis units, error bars defined in
     caption, n + replicate type stated, width mm, dpi, chartjunk) + Machado sim.
   - Narrative: methods/caption/results templates, numbers injected from
     `Design`+`Stats`. No LLM in the number path.
   - `prov/`: reproducibility bundle with pixel-hash verification.
3. **Thread-safe rendering.** Replace pyplot globals / `apply_theme` rcParams
   mutation with the OO `Figure` + `FigureCanvasAgg` + `rc_context` + a lock
   (P4's `figure.py` shows the pattern). Concurrent API jobs must not race.
4. **Canonical contract.** Reconcile your provisional `contracts.py` to `main`'s.
   Render from `Stats.groups/timecourse/plate/dose_points/dose_fit` (P2 populates
   these). `Figure.buffer_sha256`, `Report.compliance: list[ComplianceCheck]`.
5. **One dataset.** Derive fixtures from `data/`; your `build_dose()` 4PL+EC50-CI
   is the canonical dose result — keep it, but source the demo from `data/`.
6. **Nature only.** ACS/IEEE are parameter presets on the same renderer, not
   separate work. Do not build a multi-panel composer.

## Acceptance (must be green before PR ready)
```
python -m pipeline.cli figure --fixture plate --template nature   # once P4 wires the CLI
python reproduce.py                                               # pixel hash matches
python -m pytest tests/test_viz.py -q
```
- Four figure files + compliance JSON + methods paragraph produced.
- Two renders give an identical pixel-buffer hash.
- Compliance card passes on the canonical Nature figure.

## Do NOT
- Add journals/chart types/panels beyond the locked scope.
- Re-derive statistics in the renderer; consume `Stats` payloads.
- Use pyplot global state in the render path.
- Ship a second figure engine alongside P4's.
