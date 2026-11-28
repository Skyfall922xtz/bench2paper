# P4 — App, Integration, Demo

**Branch:** `p4-app`
**Owns:** `api/`, `web/`, `contracts.py`, `Makefile`, bootstrap
**Window:** T+00:00 → T+04:00
**You unblock everyone else.** The contract commit is the single most time-sensitive artifact in the room.

## Start

```powershell
git checkout main
git pull
git checkout -b p4-app
```

## Tasks, in order

1. **00:00–00:20 — bootstrap, immediately.**
   `uv venv` + install: fastapi, uvicorn, pandas, numpy, scipy, statsmodels, pingouin, pint, openpyxl, matplotlib, pillow, pyyaml, pydantic, python-multipart, pytest. Frontend: Vite + React + TS + Tailwind + react-dropzone. Add `.env.example`, `make dev`, `make demo1`, `make e2e`. Venue wifi is the biggest schedule risk — cache wheels and `node_modules` on disk, do not reinstall at 03:50.

2. **00:15–00:25 — commit `contracts.py` to `main` first.** Verbatim the dataclasses from the plan. Push it before anyone else branches, then announce. Additive-only changes afterwards.

3. **00:20–00:50 — API.** `POST /jobs` (multipart, multiple files), in-memory job registry, `asyncio.to_thread` pipeline runner, SSE event stream `{job_id, stage, status, msg, confidence}`, `GET /jobs/{id}` snapshot, `/artifacts/{job}/{file}` static mount. No Redis, no Celery, no database.

4. **00:30–01:30 — UI shell against a mock.** `web/src/mock/job.json` filled with a complete fake `JobResult`. Dropzone, 7-stage stepper driven by SSE, decision-log stream, tabs: Data / Design / Stats / Paper / Compliance / Bundle. Dark theme only. This is what keeps you parallel.

5. **01:30–02:15 — real wiring.** Data preview (20 rows), design summary, stats card with **naive vs honest p side by side**, figure viewer with template switcher, paper tab, compliance card, download buttons.

6. **02:15–02:45 — content-addressed cache.** Key = sha256(file hashes + config + template); store `JobResult` JSON + artifact directory. `make prewarm` runs the three demo files. Same files → instant replay of a *real* execution. If a file changes, the hash changes and the cache misses honestly.

7. **02:45–03:05 — `make e2e`.** Headless run of all three demo files, per-stage timings printed, hard failure on any empty field. Run it on the presentation laptop, offline.

8. **03:05–03:20 — polish.** Stage animation timing, loading copy, error toasts, `DEMO_MODE=1` fallback that serves cached runs and labels them.

9. **03:20 — freeze.** Record the 3-minute fallback video. Tag `demo`. Nobody merges features after this.

## Acceptance

```powershell
make dev
make e2e
```

Fresh clone → drop 3 files → every tab populated. Prewarmed replay under 2 seconds.

## Branch and PR

```powershell
git add -A
git commit -m "p4(app): api, ui, cache, e2e harness"
git push -u origin p4-app
gh pr create --draft --base main --head p4-app --title "P4: app + integration" --body "Gate: web slice at 01:55."
```

Draft by **01:00**, ready by **03:00**, squash-merge when green:

```powershell
gh pr ready
gh pr merge --squash --delete-branch
```

You are also the merge referee: nobody merges a PR without a green acceptance command, and nobody touches a file they do not own.
