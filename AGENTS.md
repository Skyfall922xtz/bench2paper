# AGENTS.md — Bench2Paper

Read this first. It is the contract between every agent (P1–P4) working on this
repo. It encodes the end-goal architecture, the hard rules, and the standard
approaches. If your task conflicts with this file, stop and raise it — do not
silently diverge. The canonical shared interface is `contracts.py`; this file
explains how to use it.

---

## 1. The end goal (do not lose sight of it)

Bench2Paper turns an instrument export into a **submission-ready figure + stats +
methods paragraph + the code that reproduces both**, with every decision logged.
The hardness that wins the room:

1. **Three-tier ingestion** — typed adapters, deterministic generic inference,
   and LLM-synthesized adapters that are *proven correct on a held-out file*
   before they are trusted.
2. **Honest statistics** — a real test-family decision tree with assumption
   checks, effect sizes, corrections, and a **mixed-model pseudo-replication
   correction** (the "your n is a lie" moment), backed by a **self-test suite**.
3. **Journal-grade output** — deterministic figures, compliance card, narrative
   with numbers that never pass through an LLM, and a reproducibility bundle.

Architecture must serve these. Convenience that erodes them (hand-typed numbers,
a second divergent engine, a non-serializable contract, non-deterministic
artifacts) is a defect, not a shortcut.

---

## 2. Hard rules (non-negotiable)

1. **One contract.** `contracts.py` at the repo root is the single source of
   truth. It is **stdlib-only at import** (no pandas/numpy/fastapi import) and
   **serializable** (tabular data crosses boundaries as `records`, never a
   DataFrame). Do not fork it. Do not add a second interface module. Changes are
   **additive-only** and must update this file in the same PR.
2. **LLM never touches a number.** LLMs are allowed only for: adapter synthesis
   (Tier 3), narrative *polish*, and explanations. Every statistic, every figure
   value, every methods number is computed deterministically (scipy/statsmodels/
   pingouin) and injected into templates. The held-out validation file is **never**
   sent to the LLM.
3. **Determinism or it didn't happen.** Fixtures are byte-stable (frozen seeds,
   fixed xlsx/zip timestamps). Figures strip nondeterministic metadata
   (`svg.hashsalt`, `pdf.fonttype 42`, `Date=None`). Reproducibility is verified
   by **rendered-pixel hash**, not file bytes. No `datetime.now()` in any emitted
   artifact.
4. **Provenance + confidence everywhere.** Every automated inference logs a
   `Decision(stage, what, why, confidence)`. Junk header rows are harvested into
   `raw_metadata`, never discarded. Below-threshold confidence emits one targeted
   question, not a silent guess.
5. **Fail loudly.** Adapters raise `AdapterError`/`HeaderNotFound` on a format
   mismatch rather than guessing. Unsupported containers (hdf5/mat/tdms) are
   recognized and reported, never mis-parsed.
6. **One engine per layer.** Do not reimplement another stream's layer. The API
   orchestrates; it does not re-derive ingest/stats/figures. See ownership below.
7. **One demo dataset.** The canonical fixtures live in `data/` (P1). Everyone
   derives from them; nobody invents a parallel demo dataset.
8. **`main` is integration-only.** Work on your stream branch, open a draft PR
   early, get review, squash-merge. Never push features straight to `main`.
   (PM may land foundational governance/contract changes via a reviewed PR.)
9. **No minimalistic stubs.** Ship the real logic with tests. A checkbox in a PR
   description must correspond to code that actually runs.

---

## 3. Directory ownership

| Stream | Owns | Never edits |
|---|---|---|
| **P1** ingest/schema | `ingest/`, `schema/`, `data/`, `pipeline/cli.py` (ingest/stats/synth), `tests/test_ingest.py`, `tests/test_schema.py`, `tests/test_synth.py` | `design/`, `stats/`, `viz/`, `api/`, `web/` |
| **P2** design/stats | `design/`, `stats/`, `qc/metrics.py`, `tests/test_stats.py` | `ingest/`, `schema/`, `viz/`, `api/`, `web/` |
| **P3** figures/paper | `viz/`, `narrative/`, `prov/`, `qc/compliance.py`, `tests/test_viz.py` | `ingest/`, `design/`, `stats/`, `api/`, `web/` |
| **P4** app/integration | `api/`, `web/`, `pipeline/run.py` (orchestration), `Makefile`, `pyproject.toml`, `demo/`, `contracts.py` (owner) | other streams' internals |

`contracts.py` is owned by P4 but reconciled by PM; it is the shared boundary.
`tests/__init__.py` and `tests/conftest.py` are shared — coordinate, do not fork.

---

## 4. The canonical contract (`contracts.py`)

- **Vocabularies are Literals**: `Role` (signal/time/dose/well/sample/replicate/
  factor/block/other), `Stage`, `Status`, `TestFamily`, `ChartKind`, `Template`,
  `Container`. Branch on these, not free strings.
- **`Ingest`** carries `path, sha256, container, adapter_id, confidence,
  raw_metadata, columns, records, decisions`. `records` is `list[dict[str, Cell]]`
  where `Cell = str|int|float|bool|None`. A verified synthesized adapter can
  also supply an `adapter_validation` receipt with its YAML and held-out checks. Internally an adapter may use a pandas
  DataFrame (`schema.SchemaResult.table`); convert at the boundary with
  `schema.inference.frame_to_records`. Consumers may rebuild a DataFrame locally.
- **`Stats`** carries the honest result (`test, statistic, df, p, p_adj,
  correction, effect_name, effect_size, ci, assumptions, n_used`) **plus `alt`**
  (the naive pseudo-replicated result) **plus plotting payloads** (`groups,
  timecourse, plate, dose_points, dose_fit, dose_unit`). P3 renders from these
  payloads without re-deriving statistics.
- **`JobResult`** is multi-dataset (`datasets: list[DatasetResult]`) — the demo
  drops several files. `JobEvent` is the SSE shape.
- Optional publication extensions include secondary `DatasetResult.figures` and a
  downloadable `Bundle.manifest_path`. `Stats` may carry named effects, QC values,
  and a measured self-test count from the stats engine. Use null for a p-value
  or effect size only when the reported model does not define that quantity.
- **Serialization**: use `to_dict / to_json / from_dict` (stdlib only) for the
  CLI, cache, and `reproduce.py`. `to_json` uses `allow_nan=False`.

### The orchestration seam

Every analysis engine implements the `Runner` protocol:

```python
run_pipeline(inputs: list[Path], config: dict, template: str,
             output_dir: Path, emit: Emit | None = None) -> JobResult
```

Implementation lives in `pipeline/run.py`, composing
`ingest → schema → design → stats → figure → paper → bundle`. The API selects a
runner via `BENCH2PAPER_RUNNER` (default `pipeline.run:run_pipeline`). P4's
`api/analysis/` monolith is a **reference/fallback runner only**; the production
path calls the real layers. Do not grow the monolith into a second engine.

---

## 5. Standard approaches per layer

### Ingest (P1) — three tiers
- **Tier 1 typed adapters** (`ingest/adapters/`): plate SoftMax xlsx (stack T#
  timepoint sheets, keep standards/blanks), qPCR semicolon CSV (comma decimals,
  paired), scope CSV (ms/mV/pA). Each has a `sniff(grid) -> float` and applies
  domain authority to roles/units at confidence ≥ 0.95. Registered in
  `ingest/registry.py`.
- **Tier 2 generic** (`schema/` + `GenericAdapter`): magic-byte container detect,
  delimiter scoring, header-row detection (first 30 rows), junk harvest,
  locale-aware typing, pint unit extraction, role inference, confidence + one
  targeted question below threshold.
- **Tier 3 synthesis** (`ingest/synthesizer.py`, `validator.py`, `yaml_adapter.py`,
  `llm.py`): LLM (temp 0, YAML only, examples only) proposes a spec; deterministic
  structural fallback always available; **validate on the held-out third file**
  (row count ±5%, dtype stability, units parse, well coverage ≥95%, required
  roles); max 3 retries with feedback; on pass write `adapters/synthesized/{key}.yaml`
  and register. Cache hits **re-validate** before reuse. Synthesized ids are
  namespaced `synth_*` so they never clobber a typed adapter.

### Design + stats (P2)
- Infer factors/levels, time vs endpoint, pairing (exact subject IDs), blocking,
  and **replication nesting** (biological vs technical).
- Real decision tree: 2 indep → Shapiro+Levene → t / Mann-Whitney; 2 paired →
  paired t / Wilcoxon; k → ANOVA+Tukey / Kruskal+Dunn; 2 factors → two-way +
  interaction; repeated/nested → **RM-ANOVA or mixed model**; dose → **4PL fit,
  EC50 with CI** (not Spearman).
- Always report statistic, df, exact p, effect size (Cohen's d / η²), CI,
  assumption outcomes, BH correction when k>2.
- **Pseudo-replication**: compute naive (well-level) into `Stats.alt` and honest
  (mixed model, subject random effect) into `Stats`. The demo flip must come from
  the fixture, computed, never typed.
- **Self-test suite**: synthetic ground truth across designs asserting the chosen
  test family and reference p-values. The UI badge count is computed at runtime.
- QC metrics: Z′-factor (needs the controls P1 keeps), saturation, drift, SNR,
  Hampel outliers, missing wells.

### Figures + paper + bundle (P3)
- `viz/themes.py`: one renderer, journal presets (Nature 89/183 mm, ACS, IEEE),
  Okabe-Ito palette, no top/right spines, no grid. **Thread-safe**: use the OO
  `Figure` + `FigureCanvasAgg` + `rc_context` + a lock, not pyplot globals.
- Renderers: line+SEM, box+points, z-score heatmap, 4PL with delta-method CI band.
  Significance brackets with exact p. Deterministic PNG/SVG/PDF/TIFF (600 dpi LZW).
- Compliance: inspect artists (min font pt, axis units, error bars defined,
  n + replicate type stated, width mm, dpi, chartjunk) + Machado colorblind sim.
- Narrative: methods/caption/results templates, numbers injected from
  `Design`+`Stats`. No LLM in the number path.
- Bundle: `reproduce.py` + pinned transitive requirements + input hashes +
  decision log + **pixel-buffer hash** verification.

### App (P4)
- FastAPI transport: multipart upload (size caps, filename sanitization, traversal
  guards), SSE with `Last-Event-ID` replay, artifact serving with CSP + nosniff.
- Content-addressed cache (inputs+config+template+runner revision), filelock,
  atomic publish. `web/` React six-tab app **must be in the branch** (the Makefile
  depends on it). `pyproject.toml` `testpaths` must include `tests/`.

---

## 6. Demo dataset (canonical)

`data/` fixtures, generated by `data/generate_fixtures.py` (frozen seeds,
byte-stable xlsx). **Regenerating must reproduce identical hashes.**

- `plate_run_07.xlsx`: 5 timepoint sheets T0/T2/T4/T8/T24; 6 mice (M1–M6), 3 per
  arm (Vehicle/Drug, **between-mouse**), 4 technical wells each = 24 sample wells
  per sheet, plus standards (E1–E8) and blanks (F1–F2). This is the spec's
  canonical "24 wells from 6 mice" pseudo-replication example.
- `qpcr_ct.csv`: semicolon, comma decimals, 8 samples × 2 targets × Before/After
  (paired).
- `scope_trace.csv`: semicolon, comma decimals, Time[ms]/Vm[mV]/Im[pA], 2000 rows.
- `unknown_a.txt` / `unknown_b.txt`: synthesizer examples (whitespace-aligned,
  well/conc_uM/signal_au, 12 doses × 3 reps).
- `unknown_holdout.txt`: **validator only — never feed to the synthesizer/LLM.**

Verified flip at T24: naive well-level p ≈ 0.0072, mixed-model (mouse random
effect) p ≈ 0.202. (The spec's 0.0012/0.078 are illustrative targets; the demo
numbers are whatever the frozen fixture computes — never hand-typed.)

---

## 7. Environment & workflow

- Python 3.12, `uv`. Project venv: `uv venv .venv`; install with
  `uv pip install --python .venv\Scripts\python.exe <pkgs>`. Run tests with
  `.venv\Scripts\python.exe -m pytest tests/ -q`.
- P1 deps: pandas, numpy, openpyxl, pint, pyyaml, pytest (scipy/statsmodels for
  fixture verification). Full deps in `pyproject.toml`.
- **PowerShell 5 gotchas**: no `&&`/`||`; use `;` and `if ($LASTEXITCODE -eq 0)`.
  Nested quotes break `python -c` — write scratch scripts to `%TEMP%` and run
  them with `$env:PYTHONPATH="."`. Avoid inner double-quotes in `gh api -f body=`
  values (breaks native arg parsing); read bodies from a file instead.
- Scratch/debug scripts live **outside** the repo (`%TEMP%`). Never commit them.
- Git: branch per stream (`p1-ingest`, `p2-stats`, `TRAE-B`/P3, `codex`/P4).
  Draft PR by the first gate, ready at the acceptance gate, squash-merge when
  green. `gh pr review` for feedback; resolve conflicts by adopting `main`'s
  canonical contract, not by forking.

### Acceptance commands (P1)
```
python -m pipeline.cli ingest data/plate_run_07.xlsx
python -m pipeline.cli synth data/unknown_a.txt data/unknown_b.txt --holdout data/unknown_holdout.txt
python -m pytest tests/ -q
```

---

## 8. PM decisions log (reconciling the three forks)

These calls were made to protect the end-goal architecture. They are binding
unless changed by a reviewed PR that updates this file.

1. **Canonical contract** = the merged `contracts.py` (stdlib-only, serializable
   `records`, controlled vocabularies, plotting payloads, multi-dataset
   `JobResult`). P3's stdlib-only + payload design was the base; P4's multi-dataset
   `JobResult`/`JobEvent` and the plan's role vocabulary were merged in. **P3 and
   P4 must reconcile their forks to this file** (their PRs are in request-changes).
2. **Figure engine ownership**: P3 owns `viz/`/`narrative/`/`prov/`. P4's
   `api/analysis/figure|report|bundle.py` becomes a thin adapter calling P3 (or a
   fallback reference runner). One engine, not two.
3. **Demo dataset**: P1's committed `data/` fixtures are canonical. P3's
   `stats_fixture` and P4's `demo/fixtures.py` must derive from them, not invent
   parallel designs.
4. **Stats conformance**: the production stats path (P2) must implement the mixed
   model, decision tree, assumption checks, effect sizes, BH, self-test suite, and
   4PL EC50 — P4's t-test/Spearman monolith is below spec and is fallback-only.
5. **Frontend**: P4 must push `web/` (the Makefile/`make test`/`make e2e` depend on
   it) or fix the Makefile and PR description.
6. **Foundation on main**: P1 + canonical contract + this file land on `main` via
   a reviewed PR so every stream builds from one base.

---

## 9. Definition of done (per stream)

- Code runs; acceptance command green; tests assert real behavior (no stubs).
- Contract conformant; no forked interface; no second engine.
- Deterministic artifacts; hashes stable; numbers computed, never typed.
- Decisions logged with confidence; provenance harvested.
- PR reviewed; conflicts resolved against `main`; squash-merged.
