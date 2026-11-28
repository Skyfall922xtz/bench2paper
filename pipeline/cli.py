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
