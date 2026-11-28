# P1 — Ingest & Schema

**Branch:** `p1-ingest`
**Owns:** `ingest/`, `schema/`, `data/`
**Window:** T+00:10 → T+02:30, then floater for P3/P4
**Frozen interface:** `contracts.py` (`Ingest`, `Column`, `Decision`). Read it, never edit it (additive-only after T+00:25).

## Start

```powershell
git checkout main
git pull
git checkout -b p1-ingest
```

If `contracts.py` is not on `main` yet, ping P4 and start on the fixtures below — they are on the critical path anyway.

## Tasks, in order

1. **00:10–00:25 — stub the slice.** Add `pipeline/cli.py` with `ingest` and `stats` subcommands that print the `Ingest` as JSON. P4's `make demo1` calls this; keep the exit codes honest.

2. **00:15–00:45 — author the demo fixtures by script, not by hand.** Commit both the generator and its output.
   - `data/plate_run_07.xlsx` — SoftMax-style. Rows 1–8 are junk metadata (`Operator:`, `Protocol:`, `Plate ID:`, `Read at 450nm`). Row 9 header: `Well | Sample | Time [h] | Abs 450 | Arm`. Five sheets named `T0`, `T2`, `T4`, `T8`, `T24` — one plate per timepoint (a 96-well plate cannot hold a time course; do not ship impossible data). Each sheet: 6 mice × 4 technical wells × 2 arms = 48 wells, sample IDs `M1…M6`, well IDs `A1…H12`, remaining wells blank or standards.
   - `data/qpcr_ct.csv` — semicolon-delimited, comma decimals, columns `Sample;Target;Ct;Condition`, same 8 samples before and after → paired test.
   - `data/unknown_a.txt`, `data/unknown_b.txt` — whitespace-aligned, 5 lines of jargon header, columns `well conc_uM signal_au`, 12 doses × 3 replicates.
   - `data/unknown_holdout.txt` — the validator's held-out third file. **Never** feed it to the synthesizer.

3. **00:45–01:20 — three typed adapters** returning `Ingest`, registered with sniff scores:
   `plate_softmax.py` (junk-row harvest → `raw_metadata`, sheet-name → time, plate map), `qpcr_csv.py` (locale decimals), `scope_csv.py`. If a sheet is missing a header, fail loudly rather than guessing.

4. **01:20–01:50 — generic path.** Magic-byte container detect (csv/tsv/xlsx/json/hdf5 — the last two return "recognized, unsupported"), delimiter scoring over the first 30 rows, header-row detection, comma-decimal coercion, `pint` unit parse from headers (`Time [h]`, `Abs 450`), well-ID regex `^[A-H]\d{1,2}$`, timestamp parsing. Every inference carries a confidence.

5. **01:50–02:10 — synthesizer + validator.** LLM at temperature 0, YAML only, 2 examples in. Validator runs on the holdout: row count ±5%, dtype stability, units resolve, well coverage ≥95%, every required role present. Max 3 retries with the error appended. On pass, write `adapters/synthesized/{sha256}.yaml` and register.

6. **02:10–02:30 — tests.** `pytest -q tests/test_ingest.py` with golden assertions per fixture, including junk-row harvest and confidence values.

## Acceptance

```powershell
python -m pipeline.cli ingest data/plate_run_07.xlsx
pytest -q tests/test_ingest.py
```

Prints every column with role/unit/confidence plus the decision log. The unknown file synthesizes, validates against the holdout, registers, and re-runs from cache.

## Branch and PR

```powershell
git add -A
git commit -m "p1(ingest): adapters, schema inference, synthesizer+validator"
git push -u origin p1-ingest
gh pr create --draft --base main --head p1-ingest --title "P1: ingest + schema inference" --body "Gate: vertical slice at 01:00."
```

Open the draft by **01:00**, mark ready at **01:45**, squash-merge yourself once acceptance is green:

```powershell
gh pr ready
gh pr merge --squash --delete-branch
```

Do not touch `design/`, `stats/`, `viz/`, `api/`, `web/`, or `contracts.py`.
