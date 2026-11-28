# bench2paper

**Byte Dance Trae AI Hackathon**

bench2paper turns instrument exports into traceable statistics, journal figures, manuscript drafts, and reproducible analysis bundles. The workbench streams its decisions from upload through artifact generation. [AGENTS.md](AGENTS.md) defines the shared contract and the responsibilities of each engine.

## Run locally

Install Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12 or later, and Make. Use an internet connection for the initial dependency and Chromium installation.

```sh
make setup
make dev
```

Open [the workbench](http://127.0.0.1:5173). Use **Load example files** to queue the three canonical P1 fixtures, or upload your instrument exports. The seven pipeline stages stream as the run progresses. Select a result dataset to inspect its data, design, statistics, figures, compliance checks, and bundle. On the Paper tab, changing the journal preset uses the original input selection.

The workbench uses the canonical engines:

| Stage | Entry point |
| --- | --- |
| P1 ingest and schema | `ingest.ingest_file` using the typed and generic registry. The canonical unknown demo also invokes `ingest.synthesizer` and revalidates the registered YAML recipe against P1's held-out file. |
| P2 design and statistics | `stats.engine:analyze_ingest` when installed, with `design.infer:infer_design` and `stats.selector:select_test` as separate stage entry points. The server can select alternate canonical entry points with `BENCH2PAPER_P2_DESIGN` and `BENCH2PAPER_P2_STATS`. Overrides receive canonical inputs. |
| P3 figures and paper | Public renderers in `viz`, figure checks in `qc.compliance`, manuscript text in `narrative.templates`, and figure exports plus pixel hashes in `prov.bundle`. |
| P4 orchestration | `pipeline.run:run_pipeline` composes the layers and packages their output through `contracts.Runner`. |

Ct uploads are analyzed separately by target. Use JSON job config `target` to choose the overview target.

Install or merge the canonical P2 and P3 packages to run the complete pipeline. If a required stage is absent or incompatible, the job stops at that stage and shows the error alongside completed decisions.

## Acceptance and offline demo

- `make test` runs the published P1 tests, the contract and transport regression tests, and the production frontend build.
- `make demo1` runs the canonical plate through the production pipeline.
- `make e2e` requires P1, P2, and P3. It checks each fixture and the combined submission, the canonical plate significance flip, the dose model and EC50 interval, all figure exports, standalone reproduction, cache invalidation, and the Chromium upload flow.

On the presentation machine, populate the lockfile caches with `make setup` and run `make prewarm` while all three engines are available. It caches all seven nonempty combinations of the three canonical examples for Nature, ACS, and IEEE. Keep `.cache/` and `.bench2paper/` with the checkout.

```sh
make setup-offline
make demo-verify
DEMO_MODE=1 make dev
```

Run `make demo-verify` on the presentation machine before opening the dashboard. It checks all 21 cached runs, the published artifacts, and the offline browser flow without rebuilding the cache. Open the local Vite URL and choose **Load example files**, then **Run analysis**. The plate data shows the change in statistical significance, and the unknown export shows the held-out adapter validation. Use the header selector to switch between English and 简体中文. Prewarmed replays must complete within two seconds. Use the Ubuntu environment covered by the contribution check for the presentation. Python wheels, browser binaries, and exact rendered pixels depend on the platform. Rebuild the demo cache with `make prewarm` after changing the pipeline revision. If the statistics self-test gate fails on the presentation machine, prepare and verify the cache on Ubuntu.

## Standalone HTML demo

Run `make prewarm` once with the canonical engines installed, then run
`make standalone`. Open `.bench2paper/bench2paper-demo.html` directly in a
browser. The file contains the English and Simplified Chinese dashboard, all
21 built-in replays, the figure previews, and the downloadable artifacts.
Select **Load example files**, choose a journal template, and run the analysis.
The file replays its bundled examples. Use the running app to analyze new inputs.

A prebuilt copy is committed at the repo root as `bench2paper-demo.html` and
opens directly in any browser with no server and no cache preparation.

Set `STANDALONE_HTML=/path/to/demo.html` to choose the destination.
`make standalone-test` opens the result through `file://` and verifies replay
and downloads with browser network access disabled.

## Presentation package

`presentation/` contains the presentation kit:

- `Bench2Paper.pptx` — the 12-slide deck. Every statistic and figure on the
  slides is computed from the production pipeline run on the canonical
  fixtures: the plate pseudo-replication flip (naive p ≈ 0.0072 vs mixed-model
  p ≈ 0.202, ICC ≈ 0.987), the qPCR paired result, the 4PL dose fit with the
  EC50 interval, and the rendered journal figures. No number is hand-typed.
- `speaker-script.md` — the merged speaker script: per-slide timing, talking
  points, stage directions, and Q&A answers, ending with the live-demo runbook
  and fallbacks.
- `demo-video.mp4` — the recorded end-to-end demo, for playback when a live run
  is not possible.
- `upload-files/` — the six canonical demo inputs for live uploads
  (`plate_run_07.xlsx`, `qpcr_ct.csv`, `scope_trace.csv`, `unknown_a.txt`,
  `unknown_b.txt`, `unknown_holdout.txt`). `unknown_holdout.txt` is the
  validator's held-out file and is never sent to the synthesizer LLM.

The demo flow: open the workbench or the standalone HTML, choose
**Load example files**, run the analysis, and walk the plate flip, the
held-out adapter validation receipt, the journal preset switch, and the
downloaded bundle.

## API

The API listens on `127.0.0.1:8000`. Vite proxies requests from the local workbench.

| Method | Endpoint | Behavior |
| --- | --- | --- |
| POST | `/jobs` | Accepts repeated multipart `files`, `template` (`nature`, `acs`, or `ieee`), and optional JSON `config`. Returns HTTP 202 with a job snapshot. |
| GET | `/jobs/{id}` | Returns current status, buffered progress, and the result or error. |
| GET | `/jobs/{id}/events` | Streams progress with SSE, supports `Last-Event-ID`, and ends with a `done` event. |
| GET | `/artifacts/{id}/{path}` | Downloads artifacts declared by the completed job. |
| GET | `/health`, `/demo-files` | Reports transport status and lists the local canonical examples. |

Use `config.signal` to select the analysis column when the input has multiple signal columns.

Copy `.env.example` to `.env` to choose a data directory or set a server-side runner. Results and artifacts are published atomically and cached by the input names and SHA-256 hashes, configuration, journal preset, runner revision, and P2 entry points. Increment the runner revision when the installed stage code changes. Job progress remains in memory, and completed artifacts persist in the cache.

Reproducibility bundles include the original input, contract, available project stage code, pinned dependencies, and the analysis and figure receipts. Run `python reproduce.py` in the extracted bundle to check the input hash, core statistics, and every rendered-pixel hash.
