# Technical prompt — P2 (design + statistics)

You are the P2 implementer. Read `AGENTS.md` and `contracts.py` on `main` FIRST.
This is a **deeper, not bigger** task: do not add test families or features. Make
the statistics you already have *real, canonical-conformant, and provable on the
one demo dataset*. Your math is the best on any branch — the job is integration
and proof, not more math.

Target: the implementer on branch **`p2-stats`** (PR #4, "P2: design + statistics core").
Owns: `design/`, `stats/`, `qc/metrics.py`, `tests/test_stats.py`,
`tests/test_qc.py`. Never edit `ingest/`, `schema/`, `viz/`, `api/`, `web/`, `contracts.py`.

## Hard rules (from AGENTS.md)
- One canonical contract (`main:contracts.py`). No fork. Additive-only.
- LLM never touches a number. Every statistic computed (scipy/statsmodels/pingouin).
- Determinism: seeded everything; no `datetime.now()` in outputs.
- One demo dataset: `data/` (P1). Fail loudly on bad input.
- `main` via reviewed PR only.

## The six depth moves, applied to P2
1. **One true vertical slice.** Your `select_test` / `pseudoreplication_comparison`
   must be callable by `pipeline/run.py` on the canonical plate file and return a
   canonical `Stats`. Expose a clean entry point the orchestrator can call.
2. **Bulletproof pseudoreplication.** The honest test is a real MixedLM (you have
   this). Make it run on `data/plate_run_07.xlsx` and **assert the flip in a test**
   (naive well-level p < 0.01, honest subject-level p > 0.05). The number is
   computed from the frozen fixture, never typed.
3. **Self-test suite as the receipt.** Build the runtime-counted ground-truth
   matrix: design family × normality × effect-present × nesting. Assert the
   selector picks the correct family and matches reference p-values within
   tolerance. The UI badge count is computed at runtime, not hardcoded.
4. **Prove determinism.** Seeded bootstrap CIs (you have rng(0)); ensure repeated
   runs give identical results. No nondeterministic inference.
5. **Contract test at the seam.** A test that constructs canonical `Design`/`Stats`
   from the canonical fixture and round-trips through `contracts.to_json/from_dict`.
6. **Make the hardness legible.** Emit the plotting payloads P3 needs (below) and
   the naive-vs-honest pair so the UI can show the flip card.

## Blocking fixes (from PM review of PR #4 — do these first)
1. **Canonical contract conformance.** Verified failures against `main`:
   - `Design.__init__() missing 3 required positional arguments: 'response', 'response_unit', 'subject_col'`
   - `Stats.__init__() got an unexpected keyword argument 'effect'`
   Fix construction (keep the math):
   - `Design`: add `response` (signal name), `response_unit` (pint symbol), `subject_col`.
   - `Stats`: `df` → `tuple[float, ...]` (prose like "6 subject clusters" goes in
     `notes`, not `df`); split `effect=("name", x)` into `effect_name: str` +
     `effect_size: float`; `notes` → `dict[str, str]`.
   - **Populate plotting payloads**: `groups` (GroupSummary at biological level),
     `timecourse` (Timepoint per t), `plate` (PlateWell incl. controls),
     `dose_points` + `dose_fit` (FourPL with cov + ec50_ci) + `dose_unit`. P3 renders
     from these without re-deriving statistics.
2. **Detect canonical replication.** `data/plate_run_07.xlsx` uses `Sample`=M1–M6
   and `Well`=A1–D6 (4 technical wells per sample per arm per timepoint) — NOT
   `M#-W#` IDs. Detect technical replication from the structure (multiple wells
   per subject per factor/time cell), not only the `-W` regex. Otherwise the
   canonical plate infers `rm_anova` and `pseudoreplication_comparison` raises.
3. **Filter controls.** Canonical `Arm` ∈ {Vehicle, Drug, Standard, Blank}. Filter
   to study arms for the comparison; route Standard/Blank to QC (Z′ needs them).
   Coordinate the boundary with P1 (ingest keeps controls; stats filters).
4. **One dataset.** Keep `stats/fixtures.py` synthetic frames for controlled unit
   ground-truth, but the demo + integration test use `data/` fixtures.
5. **Push a coherent state.** Your worktree imports `stats.engine` (not in the PR).
   Rebase on `main`, push runnable code that collects and passes against the
   canonical contract.

## Acceptance (must be green before PR ready)
```
python -m pytest tests/test_stats.py tests/test_qc.py -q        # against main's contracts.py
python -m pytest tests/test_stats.py -k pseudoreplication -q    # flip on data/plate_run_07.xlsx
```
- A test asserts naive p < 0.01 and honest p > 0.05 on the canonical plate.
- The self-test matrix runs and prints a computed N/N count.
- `Stats`/`Design` round-trip through `contracts.to_json` / `from_dict`.

## Do NOT
- Add survival/Bayesian/equivalence tests, more families, or more adapters.
- Fork the contract or invent a parallel demo dataset.
- Hand-type any p-value or effect size.
- Grow `stats/engine` into a second pipeline; expose functions the orchestrator calls.
