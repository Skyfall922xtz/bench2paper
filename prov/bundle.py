"""Reproducibility bundle.

Emits, into one directory:
  * ``manifest.json``     -- every figure spec, design, stats, report,
                             compliance results, input hashes, decision log,
                             and pinned library versions.
  * ``reproduce.py``      -- standalone script that re-renders each figure from
                             its spec and verifies the *pixel-buffer* hash
                             (never the output file hash).
  * ``requirements.txt``  -- pinned versions.
  * ``figures/``          -- the four exported formats per figure.
  * ``decision_log.json`` -- the full decision trail.

``python reproduce.py`` re-exports the figures and exits non-zero if any
rendered buffer hash differs from the manifest.
"""

from __future__ import annotations

import importlib.metadata
import json
import platform
import shutil
from pathlib import Path

from matplotlib.figure import Figure as MplFigure

from contracts import Bundle, Decision, Design, Figure, Report, Stats, to_dict, to_json
from viz.export import buffer_hash, export_figure
from viz.renderers import rerender_from_spec
from viz.themes import Theme

REPRODUCE_PY = '''#!/usr/bin/env python
"""Standalone reproduction of the bench2paper P3 figures.

Reads ``manifest.json`` next to this file, re-renders every figure from its
spec, and verifies the rendered *pixel-buffer* SHA-256 against the manifest.
Re-exports all four formats into ``reproduced/``.  Exits 0 only if every buffer
hash matches.  Requires the pinned packages in ``requirements.txt`` and the
``viz`` package (located automatically via the manifest's repo_root).
"""
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

HERE = Path(__file__).resolve().parent
manifest = json.loads((HERE / "manifest.json").read_text(encoding="utf-8"))

# Prefer the vendored copy shipped inside the bundle (fully standalone); fall
# back to the source repo only if the vendor dir is absent.
candidates = [str(HERE / "_vendor"), manifest.get("repo_root"), str(HERE)]
p = HERE
for _ in range(6):
    candidates.append(str(p))
    p = p.parent
for c in candidates:
    if c and (Path(c) / "viz" / "renderers.py").exists():
        sys.path.insert(0, c)
        break

from viz.export import buffer_hash, export_figure  # noqa: E402
from viz.renderers import rerender_from_spec  # noqa: E402
from viz.themes import get_theme  # noqa: E402

repro_dir = HERE / "reproduced"
repro_dir.mkdir(exist_ok=True)

ok = True
for fig in manifest["figures"]:
    figure, mf = rerender_from_spec(fig["spec"])
    got = buffer_hash(mf, dpi=fig["dpi"])
    want = fig["buffer_sha256"]
    match = got == want
    ok = ok and match
    theme = get_theme(fig["template"])
    export_figure(mf, repro_dir, fig["id"], theme, dpi=fig["dpi"])
    print(f"{fig['id']:18s} buffer {'MATCH' if match else 'MISMATCH'} {got[:12]}")

print("REPRODUCED: all buffer hashes match" if ok else "FAILED: buffer hash mismatch")
sys.exit(0 if ok else 1)
'''


def _versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for pkg in ("numpy", "scipy", "matplotlib", "pillow"):
        try:
            out[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            out[pkg] = "unknown"
    return out


def _req_base(req: str) -> str:
    """Strip markers/extras/version specifiers to a bare distribution name."""
    base = req.split(";")[0].split("[")[0]
    for op in ("===", "==", ">=", "<=", "!=", "~=", ">", "<"):
        base = base.split(op)[0]
    return base.strip()


def pinned_requirements() -> str:
    """Pin the full transitive closure of the render stack (AGENTS: transitive).

    Walking ``importlib.metadata.requires`` gives the same set a fresh venv would
    install, so ``pip install -r requirements.txt`` reproduces the exact render
    environment (fonts/metrics included via matplotlib's bundled DejaVu).
    """
    seen: dict[str, str] = {}
    stack = ["numpy", "scipy", "matplotlib", "pillow"]
    while stack:
        name = stack.pop()
        key = name.lower().replace("-", "_")
        if key in seen:
            continue
        try:
            seen[key] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        for req in importlib.metadata.requires(name) or []:
            if "extra ==" in req:  # optional extras are not needed to render
                continue
            base = _req_base(req)
            if base and base.lower().replace("-", "_") not in seen:
                stack.append(base)
    return "\n".join(f"{k}=={v}" for k, v in sorted(seen.items())) + "\n"


def build_bundle(
    out_dir: str | Path,
    figures: list[tuple[Figure, MplFigure]],
    design: Design,
    stats: Stats,
    report: Report,
    compliance: list[tuple[str, bool, str]],
    input_hashes: dict[str, str],
    decisions: list[Decision],
    theme: Theme,
    repo_root: str | Path,
    sources: list[tuple[Design, Stats]] | None = None,
) -> Bundle:
    """``sources`` lists every (Design, Stats) rendered into ``figures``; a figure
    belongs to dataset ``spec["dataset"]`` (0 when untagged).  The positional
    ``design``/``stats`` stay for the single-dataset publication seam."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(exist_ok=True)

    # Vendor the render code + contract so reproduce.py is standalone (runs with
    # only the pinned requirements, no source repo needed).
    repo_root = Path(repo_root)
    vendor = out_dir / "_vendor"
    vendor.mkdir(exist_ok=True)
    shutil.copyfile(repo_root / "contracts.py", vendor / "contracts.py")
    shutil.copytree(repo_root / "viz", vendor / "viz", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))

    fig_dicts = []
    figure_hashes: dict[str, str] = {}
    for figure, _mf in figures:
        # Canonical hash comes from re-rendering the SPEC -- the exact path
        # reproduce.py uses -- so it is independent of any mutation the working
        # figure suffered during export/compliance. This is the reproducibility
        # contract: spec -> pixel buffer -> hash.
        _, canonical = rerender_from_spec(figure.spec)
        figure.buffer_sha256 = buffer_hash(canonical, dpi=figure.dpi)
        figure.files = export_figure(canonical, fig_dir, figure.id, theme, dpi=figure.dpi)
        figure_hashes[figure.id] = figure.buffer_sha256
        fig_dicts.append(to_dict(figure))

    datasets = list(sources) if sources else [(design, stats)]
    manifest = {
        "schema": 1,
        "template": theme.name,
        "repo_root": str(Path(repo_root).resolve()),
        "versions": _versions(),
        "figures": fig_dicts,
        # Every dataset that was rendered, each with the figures it produced.
        "datasets": [
            {
                "design": to_dict(dsn),
                "stats": to_dict(stt),
                "figures": [f["id"] for f in fig_dicts if f["spec"].get("dataset", 0) == i],
            }
            for i, (dsn, stt) in enumerate(datasets)
        ],
        # Kept for readers of the single-dataset manifest.
        "design": to_dict(design),
        "stats": to_dict(stats),
        "report": to_dict(report),
        "compliance": [{"rule": r, "passed": bool(p), "detail": d} for r, p, d in compliance],
        "input_hashes": input_hashes,
        "decision_log": [to_dict(d) for d in decisions],
    }
    (out_dir / "manifest.json").write_text(to_json(manifest), encoding="utf-8")
    (out_dir / "requirements.txt").write_text(pinned_requirements(), encoding="utf-8")
    (out_dir / "reproduce.py").write_text(REPRODUCE_PY, encoding="utf-8")
    (out_dir / "decision_log.json").write_text(to_json(decisions), encoding="utf-8")

    return Bundle(
        archive=str(out_dir),
        reproduce_py=str(out_dir / "reproduce.py"),
        requirements=str(out_dir / "requirements.txt"),
        input_hashes=input_hashes,
        decision_log=decisions,
        figure_hashes=figure_hashes,
        manifest=manifest,
    )