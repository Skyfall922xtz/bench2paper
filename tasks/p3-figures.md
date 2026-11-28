# P3 — Figures, Compliance, Paper, Bundle

**Branch:** `p3-figures`
**Owns:** `viz/`, `narrative/`, `prov/`, `qc/compliance.py`
**Window:** T+00:15 → T+03:20
**Frozen interface:** `contracts.py` (`Figure`, `Report`, `Bundle`). Read it, never edit it.

## Start

```powershell
git checkout main
git pull
git checkout -b p3-figures
```

You are never blocked on P2: hand-build a `Stats` fixture in `tests/fixtures/` from `contracts.py` in the first ten minutes and render against it all day.

## Tasks, in order

1. **00:15–00:40 — themes.** Nature preset: 89mm single / 183mm double, 5–7pt fonts, 0.25–0.5pt lines. ACS and IEEE as parameter presets on the same renderer (no separate code paths). Okabe-Ito palette, no top/right spines, no grid by default.

2. **00:40–01:30 — four renderers.** Line + SEM band (time courses), box + overlaid data points (groups), z-scored plate heatmap, 4PL dose-response curve with CI. Significance brackets with exact-p formatting (`p<0.001`, else 3 significant figures). Every renderer returns a `Figure.spec` rich enough to re-render and to compliance-check.

3. **01:30–02:00 — exports.** PNG 600dpi, SVG, PDF, TIFF (LZW, 600dpi) via `pil_kwargs`. `bbox_inches="tight"` with a fixed pad. Strip nondeterminism: `metadata={"Date": None}` and a fixed `svg.hashsalt`.

4. **02:00–02:30 — compliance checker.** Inspect matplotlib artists, never pixels: minimum font pt, axis units present, error bars present and defined in the caption, n and replicate type stated, figure width in mm, DPI, chartjunk rules. Add a colorblind simulation (Machado matrix on linear RGB) and emit `list[tuple[rule, passed, detail]]`.

5. **02:30–02:50 — narrative templates.** Methods, caption, results draft in journal voice with slots filled from `Design` + `Stats`: `Data are mean ± SEM (n = 6 biological replicates). Comparisons used two-way ANOVA with Tukey post-hoc (F(2,45)=…, p=…).` No LLM in this path.

6. **02:50–03:10 — reproducibility bundle.** Emit standalone `reproduce.py` from the manifest, pinned `requirements.txt`, input hashes, and the full decision log. Verify by hashing the rendered pixel buffer, not the output file.

7. **03:10–03:20 — eyeball every artifact once** at 100% zoom. Fix the three worst typographic failures only.

## Acceptance

```powershell
python -m pipeline.cli figure data/plate_run_07.xlsx --template nature
python reproduce.py
```

Four figure files + compliance JSON + methods paragraph appear; the rerun reproduces a matching buffer hash.

## Branch and PR

```powershell
git add -A
git commit -m "p3(viz): journal themes, renderers, compliance, narrative, bundle"
git push -u origin p3-figures
gh pr create --draft --base main --head p3-figures --title "P3: figure engine + paper + bundle" --body "Gate: wow slice at 02:45."
```

Draft by **01:15**, ready by **03:10**, squash-merge when green:

```powershell
gh pr ready
gh pr merge --squash --delete-branch
```

Do not touch `ingest/`, `design/`, `stats/`, `api/`, `web/`, or `contracts.py`.
