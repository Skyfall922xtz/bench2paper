# bench2paper

bench2paper turns instrument exports into traceable statistics, journal figure exports, methods and caption drafts, and a bundle that reproduces the analysis. The workbench streams its decisions from upload through artifact generation.

## Run locally

Install Python 3.13, [uv](https://docs.astral.sh/uv/), Node.js 22.12 or later, and Make. On the first run, use an internet connection to populate the local dependency and Chromium caches.

```sh
make setup
make dev
```

Open [the workbench](http://127.0.0.1:5173). Load the three example files, or upload compatible instrument exports, and choose **Run analysis**. The seven stages stream as the analysis runs. Use the dataset selector to switch between instruments. The Paper tab can render a new journal template while preserving the original input selection.

The API listens on `127.0.0.1:8000`. Vite forwards workbench requests to it. Copy `.env.example` to `.env` to set the data directory, runner, or demo mode.

## Offline demo

```sh
make prewarm
make setup-offline
DEMO_MODE=1 make dev
```

Prewarm runs each synthetic fixture alone and all three together for Nature, ACS, and IEEE. The generated fixtures have stable bytes. Demo mode labels a replay and returns a clear error for any selection that hasn't been prewarmed. Keep the checkout's `.cache/` and `.bench2paper/` directories on the presentation machine. Populate the dependency cache on that machine because Python wheels and Chromium are platform-specific.

- `make demo1` runs the synthetic plate workbook and prints stage timings.
- `make test` runs the API and analysis tests and builds the TypeScript frontend.
- `make e2e` runs the three instruments alone and together, verifies replay under two seconds, changes input bytes and a journal template to check cache misses, reruns each reproducibility script, and tests the workbench in headless Chromium.

## Analysis and artifacts

The bundled runner handles these instrument layouts:

| Input | Analysis |
| --- | --- |
| SoftMax-style XLSX with Well, Sample, Time [h], Abs 450, and Arm | Averages wells within sample, arm, and time, then compares sample-level summaries. Shows the naive well-level result alongside the design-aware result. |
| Delimited Ct table with Sample, Target, Ct, and Condition | Matches sample IDs within the selected target and compares two conditions with paired measurements. Accepts semicolon delimiters and comma decimals. |
| Delimited or whitespace-aligned well, conc_uM, signal_au table | Reports an exploratory concentration trend using dose means and plots the dose response. Biological replication remains unknown when subject IDs are absent. |

The figures are available as PNG, SVG, PDF, and TIFF. Compliance checks measure properties of the selected preset. Each ZIP includes the original uploaded dataset, normalized observations, decision log, analysis source, pinned requirements, and figure exports. Run the bundled `reproduce.py` with the recorded Python environment to verify the input and rendered-pixel hashes. Exact pixel verification depends on the rendering runtime.

## API and pipeline contract

| Method | Endpoint | Behavior |
| --- | --- | --- |
| POST | `/jobs` | Accepts repeated multipart `files`, a `template` (`nature`, `acs`, or `ieee`), and optional JSON `config`. Returns a job snapshot with HTTP 202. |
| GET | `/jobs/{id}` | Returns current status, buffered progress, and the result or error. |
| GET | `/jobs/{id}/events` | Streams ordered progress with SSE, supports `Last-Event-ID`, and ends with a `done` event. |
| GET | `/artifacts/{id}/{path}` | Serves the figure exports and reproducibility artifacts listed in the completed result. |
| GET | `/health`, `/demo-files` | Reports API status and lists available synthetic example files. |

The proposed shared types live in `contracts.py`. The app calls `api.analysis:run_pipeline` by default. Set `BENCH2PAPER_RUNNER=module:callable` to integrate another runner with the same signature. Bump `BENCH2PAPER_RUNNER_REVISION` when an integrated runner's output changes. The built-in Ct runner accepts `{"target":"…"}` in `config` when a file contains multiple targets.

Job IDs and progress are held in memory. Completed results and their artifacts are published together to a disk cache keyed by input names, input SHA-256 hashes, configuration, journal template, and runner revision. The cache survives process restarts and contains uploaded inputs inside each reproducibility archive. The workbench is designed for local sessions.
