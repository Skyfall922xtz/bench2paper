# P2 — Design Inference & Statistics

**Branch:** `p2-stats`
**Owns:** `design/`, `stats/`, `qc/metrics.py`
**Window:** T+00:10 → T+03:20 (least fungible stream; do not swap after 01:00)
**Frozen interface:** `contracts.py` (`Design`, `Replication`, `Stats`). Read it, never edit it.

## Start

```powershell
git checkout main
git pull
git checkout -b p2-stats
```

## Tasks, in order

1. **00:10–00:30 — spike the highest technical risk first.** Build a toy frame with 6 subjects × 4 technical replicates × 2 arms and get a real result from `pingouin.mixed_anova` + `pairwise_tests`, and from `statsmodels.mixedlm` as fallback. Whichever works cleanly, write the choice as a comment in `stats/models.py`. Decide by **00:45**; do not still be probing at 01:00.

2. **00:30–01:10 — `design/infer.py`.** Roles → factors and levels, time vs endpoint, pairing by exact subject IDs across time, blocking from plate/batch columns, replication nesting from ID pattern `M3-W2` (biological vs technical). Emit `test_family` and the decision log.

3. **01:10–01:50 — `stats/selector.py`.** Real decision tree: 2 independent groups → Shapiro + Levene → t / Mann-Whitney; 2 paired → paired t / Wilcoxon; k groups → one-way ANOVA + Tukey / Kruskal-Wallis + Dunn; 2 factors → two-way with interaction; repeated measures → RM-ANOVA or mixed model; dose → 4PL. Always return statistic, df, exact p, effect size (Cohen's d / η²), CI, which assumptions passed, and the BH correction when k>2.

4. **01:50–02:20 — pseudo-replication.** Compute the naive well-level test and the mixed model, store the honest one in `Stats` and the naive in `Stats.alt`. Tune the plate fixture's generator with a frozen seed until naive p < 0.005 and honest p > 0.05 (high ICC, small mouse-level effect). Commit the file and assert both numbers in a test — the demo numbers must be computed, never typed.

5. **02:20–02:45 — self-test suite.** Parametrized matrix: design family × normality × effect present/absent × nest depth. Assert the chosen test family and p within tolerance of golden values. The badge count is computed at runtime; never claim 200.

6. **02:45–03:05 — QC metrics dict.** Z′ = 1 − 3(σ₊+σ₋)/|μ₊−μ₋|, saturation %, baseline drift slope (linear fit on vehicle wells), SNR, missing-well count, Hampel/MAD outlier count.

7. **03:05–03:20 — hand-off strings.** Put exactly the facts P3's templates need into `Stats.notes` / `Design`: n, replicate type, correction name, assumption outcomes. No prose here.

## Acceptance

```powershell
python -m pipeline.cli stats data/plate_run_07.xlsx
pytest -q tests/test_stats.py
```

CLI prints both p-values side by side; suite is green; self-test count is honest.

## Branch and PR

```powershell
git add -A
git commit -m "p2(stats): design inference, selector, pseudoreplication, self-tests"
git push -u origin p2-stats
gh pr create --draft --base main --head p2-stats --title "P2: design + statistics core" --body "Gate: vertical slice at 01:00."
```

Draft by **01:00**, ready by **02:30**, squash-merge when green:

```powershell
gh pr ready
gh pr merge --squash --delete-branch
```

Do not touch `ingest/`, `viz/`, `api/`, `web/`, or `contracts.py`.
