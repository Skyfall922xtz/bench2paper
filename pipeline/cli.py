"""Bench2Paper pipeline CLI (P1 slice).

Subcommands
-----------
ingest <file>            Sniff -> schema -> typed Ingest, printed as JSON.
stats  <file>            Ingest, then hand off to the stats engine (P2) if present.
synth  <a> <b> --holdout <c>   Synthesize a YAML adapter, validate on the held-out
                         third file, register it, and report.
registry                 List registered adapters.

Exit codes: 0 ok | 2 ingest/adapter error | 3 synthesis/validation error.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from contracts import Ingest
from ingest import file_sha256, ingest_file
from ingest.errors import IngestError, SynthesisError, UnsupportedContainer, ValidationError


def _json_default(o):
    if hasattr(o, "item"):  # numpy scalar
        return o.item()
    if isinstance(o, Path):
        return str(o)
    return str(o)


def ingest_to_dict(ing: Ingest, preview: int = 20) -> dict:
    return {
        "path": ing.path,
        "sha256": ing.sha256,
        "container": ing.container,
        "adapter_id": ing.adapter_id,
        "confidence": ing.confidence,
        "raw_metadata": ing.raw_metadata,
        "columns": [dataclasses.asdict(c) for c in ing.columns],
        "row_count": ing.row_count,
        "preview_rows": ing.records[:preview],
        "decisions": [dataclasses.asdict(d) for d in ing.decisions],
    }


def _emit(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=_json_default))


def cmd_ingest(args) -> int:
    ing = ingest_file(args.file)
    _emit(ingest_to_dict(ing, args.preview))
    return 0


def cmd_stats(args) -> int:
    ing = ingest_file(args.file)
    payload = ingest_to_dict(ing, args.preview)
    try:
        import stats  # noqa: F401  (P2 owns this package)

        payload["stats_engine"] = "available"
        # P2 wires the real selector here; P1 only guarantees the Ingest handoff.
    except ImportError:
        payload["stats_engine"] = "pending (P2)"
        print("[stats] stats engine not present yet; emitting Ingest handoff only", file=sys.stderr)
    _emit(payload)
    return 0


def cmd_synth(args) -> int:
    from ingest.registry import default_registry
    from ingest.synthesizer import synthesize_adapter

    reg = default_registry()
    res = synthesize_adapter(args.examples, args.holdout, registry=reg, max_retries=args.retries)
    _emit({
        "adapter_id": res.adapter_id,
        "source": res.source,
        "attempts": res.attempts,
        "yaml_path": res.yaml_path,
        "validation": {"passed": res.report.passed, "confidence": res.report.confidence, "checks": res.report.checks},
        "spec": res.spec,
        "decisions": [dataclasses.asdict(d) for d in res.decisions],
    })
    return 0 if res.report.passed else 3


def cmd_registry(args) -> int:
    from ingest.registry import default_registry

    _emit({"adapters": default_registry().ids()})
    return 0


def cmd_figure(args) -> int:
    """P3 figure stage: render journal figures + compliance + paper + bundle.

    Inputs: a Stats JSON ({"design","stats"}), or --fixture {plate,dose,demo}
    derived from the canonical data/ fixtures.  Instrument files require P2's
    stats engine; until it lands, use --fixture or a Stats JSON.
    """
    from contracts import Design, Stats, from_dict
    from pipeline.figure import hashes_for, run_figure
    from viz.themes import get_theme

    repo_root = Path(__file__).resolve().parent.parent
    theme = get_theme(args.template)

    if args.fixture:
        from tests.fixtures import stats_fixture as F

        plate_in = [F.HERE / "stats_plate.json", F.DATA / "plate_run_07.xlsx"]
        dose_in = [F.HERE / "stats_dose.json", F.DATA / "unknown_a.txt"]
        if args.fixture == "plate":
            sources, inputs = [F.build_plate()], plate_in
        elif args.fixture == "dose":
            sources, inputs = [F.build_dose()], dose_in
        else:
            sources, inputs = [F.build_plate(), F.build_dose()], plate_in + dose_in
    elif args.input:
        path = Path(args.input)
        if not path.exists():
            print(f"[figure-error] input not found: {path}", file=sys.stderr)
            return 2
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            sources, inputs = [(from_dict(Design, data["design"]),
                                from_dict(Stats, data["stats"]))], [path]
        else:
            # Raw instrument file: P1 ingest_file -> P2 stats.engine.analyze_ingest
            # -> P3 figure/paper/bundle (run_figure). Statistics come from P2; P3
            # only renders the canonical Stats payloads.
            from dataclasses import replace as _replace
            from ingest import ingest_file
            from pipeline.run import _analysis_config
            from stats.engine import analyze_ingest

            try:
                ing = ingest_file(path)
                if not any(c.role == "signal" for c in ing.columns):
                    print(f"[figure-error] {path.name}: ingest yielded no signal column",
                          file=sys.stderr)
                    return 2
                opts = _analysis_config(_replace(ing, path=path.name), {})
                design, stats = analyze_ingest(ing, endpoint=opts.get("endpoint"))
            except (IngestError, UnsupportedContainer, ValueError) as exc:
                print(f"[figure-error] {exc}", file=sys.stderr)
                return 2
            sources, inputs = [(design, stats)], [path]
    else:
        print("[figure-error] provide an INPUT Stats JSON or --fixture {plate,dose,demo}",
              file=sys.stderr)
        return 2

    summary = run_figure(sources, theme, args.out, hashes_for(inputs), repo_root)
    print(f"template : {theme.name}  ({theme.single_mm:g}mm single / {theme.double_mm:g}mm double)")
    print(f"figures  : {', '.join(summary['figures'])}")
    for fid, files in summary["figure_files"].items():
        print(f"  {fid}: {', '.join(sorted(files))}")
    print(f"compliance: {'PASS' if summary['compliance_pass'] else 'FAIL'}")
    print(f"bundle   : {summary['bundle_dir']}")
    print(f"reproduce: python {summary['reproduce_py']}")
    print(f"methods  : {summary['out_dir']}/methods.txt")
    print("\n" + summary["methods"])
    return 0 if summary["compliance_pass"] else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pipeline.cli", description="Bench2Paper ingest CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("ingest", help="sniff + schema + typed ingest -> JSON")
    pi.add_argument("file")
    pi.add_argument("--preview", type=int, default=20)
    pi.set_defaults(fn=cmd_ingest)

    ps = sub.add_parser("stats", help="ingest handoff to the stats engine (P2)")
    ps.add_argument("file")
    ps.add_argument("--preview", type=int, default=20)
    ps.set_defaults(fn=cmd_stats)

    py = sub.add_parser("synth", help="synthesize + validate + register a YAML adapter")
    py.add_argument("examples", nargs="+", help="2 example files (never the holdout)")
    py.add_argument("--holdout", required=True, help="held-out third file for validation")
    py.add_argument("--retries", type=int, default=3)
    py.set_defaults(fn=cmd_synth)

    pr = sub.add_parser("registry", help="list registered adapters")
    pr.set_defaults(fn=cmd_registry)

    pf = sub.add_parser("figure", help="P3: journal figures + compliance + paper + bundle")
    pf.add_argument("input", nargs="?", help="Stats JSON or instrument file (P1 ingest -> P2 stats -> P3 figure)")
    pf.add_argument("--template", default="nature", choices=["nature", "acs", "ieee"])
    pf.add_argument("--out", default="out", help="output directory")
    pf.add_argument("--fixture", choices=["plate", "dose", "demo"],
                    help="render canonical-data fixtures instead of an input file")
    pf.set_defaults(fn=cmd_figure)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (UnsupportedContainer, IngestError) as exc:
        print(f"[ingest-error] {exc}", file=sys.stderr)
        return 2
    except (SynthesisError, ValidationError) as exc:
        print(f"[synthesis-error] {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
