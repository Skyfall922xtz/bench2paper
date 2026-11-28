"""Bench2Paper pipeline CLI.

Subcommands
-----------
ingest <file>            Sniff -> schema -> typed Ingest, printed as JSON.
stats  <file>            Ingest and run the canonical statistics engine, printed as JSON.
synth  <a> <b> --holdout <c>   Synthesize a YAML adapter, validate on the held-out
                         third file, register it, and report.
figure <file>            Render figures, manuscript text, and a reproducibility bundle.
registry                 List registered adapters.

Exit codes: 0 OK | 1 figure review | 2 input/analysis error | 3 synthesis/validation error.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile

from contracts import Ingest, to_dict, to_json
from ingest import ingest_file
from ingest.errors import IngestError, SynthesisError, UnsupportedContainer, ValidationError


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
    # Keep JSON decodable through legacy Windows stdout encodings. The escapes
    # round-trip to the original Unicode text in every JSON parser.
    print(json.dumps(to_dict(obj), indent=2, ensure_ascii=True, allow_nan=False))


def cmd_ingest(args) -> int:
    ing = ingest_file(args.file)
    _emit(ingest_to_dict(ing, args.preview))
    return 0


def cmd_stats(args) -> int:
    from pipeline.run import analyze_source

    ingested, design, stats = analyze_source(Path(args.file), {})
    payload = ingest_to_dict(ingested, args.preview)
    payload.update(stats_engine="available", design=design, stats=stats)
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


def _print_figure_summary(summary, theme) -> int:
    lines = [
        f"template : {theme.name}  ({theme.single_mm:g}mm single / {theme.double_mm:g}mm double)",
        f"figures  : {', '.join(summary['figures'])}",
    ]
    lines.extend(f"  {fid}: {', '.join(sorted(files))}" for fid, files in summary["figure_files"].items())
    lines.extend([
        f"compliance: {'PASS' if summary['compliance_pass'] else 'FAIL'}",
        f"bundle   : {summary['bundle_dir']}",
    ])
    if archive := summary.get("archive"):
        lines.append(f"archive  : {archive}")
    lines.extend([
        f'reproduce: python "{summary["reproduce_py"]}"',
        f"methods  : {summary['out_dir']}/methods.txt",
        "",
        summary["methods"],
    ])
    message = "\n".join(lines)
    if encoding := sys.stdout.encoding:
        message = message.encode(encoding, errors="backslashreplace").decode(encoding)
    print(message)
    return 0 if summary["compliance_pass"] else 1


def _figure_from_input(path: Path, template: str, output: Path) -> dict:
    from pipeline.run import run_pipeline

    dataset = run_pipeline([path], {}, template, output).datasets[0]
    report = dataset.report
    archive = output / dataset.bundle.archive
    bundle_dir = output / "bundle"
    figures_dir = output / "figures"
    figures_dir.mkdir(exist_ok=True)
    figures = dataset.figures or [dataset.figure]
    for figure in figures:
        for relative in figure.files.values():
            source = output / relative
            copyfile(source, figures_dir / source.name)
    with ZipFile(archive) as bundle:
        bundle.extractall(bundle_dir)
    (output / "methods.txt").write_text(report.methods + "\n", encoding="utf-8")
    (output / "results.txt").write_text(report.results + "\n", encoding="utf-8")
    (output / "compliance.json").write_text(to_json(report.compliance) + "\n", encoding="utf-8")
    (output / "report.json").write_text(to_json(report) + "\n", encoding="utf-8")
    return {
        "figures": [figure.id for figure in figures],
        "figure_files": {figure.id: figure.files for figure in figures},
        "compliance_pass": bool(report.compliance) and all(check.passed for check in report.compliance),
        "bundle_dir": bundle_dir,
        "archive": archive,
        "reproduce_py": bundle_dir / dataset.bundle.reproduce_py,
        "methods": report.methods,
        "out_dir": output,
    }


def cmd_figure(args) -> int:
    """Render a raw instrument input or publish already-computed statistics."""
    from contracts import Design, Stats, from_dict
    from viz.themes import get_theme

    theme = get_theme(args.template)
    output = Path(args.out)
    path = Path(args.input) if args.input else None

    try:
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
        elif path is None:
            raise ValueError("Provide an instrument file, Stats JSON, or --fixture {plate,dose,demo}.")
        elif not path.is_file():
            raise ValueError(f"Input not found: {path}")
        else:
            data = None
            if path.suffix.lower() == ".json":
                try:
                    data = json.loads(path.read_bytes())
                except (UnicodeDecodeError, json.JSONDecodeError):
                    # Let the canonical ingester detect the encoding and report invalid
                    # JSON. Only a recognized statistics envelope bypasses ingestion.
                    pass
            if not isinstance(data, dict) or {"design", "stats"}.isdisjoint(data):
                if data is None:
                    # A plain instrument file: guard with the canonical ingest and
                    # signal check (same wording as pipeline.figure) before the
                    # full runner publishes the bundle receipt.
                    from ingest import ingest_file

                    ing = ingest_file(path)
                    if not any(c.role == "signal" for c in ing.columns):
                        raise ValueError(f"{path.name}: ingest yielded no signal column")
                return _print_figure_summary(_figure_from_input(path, args.template, output), theme)
            if not all(isinstance(data.get(key), dict) for key in ("design", "stats")):
                raise ValueError(f"{path}: Stats JSON must contain design and stats objects.")
            try:
                sources = [(from_dict(Design, data["design"]), from_dict(Stats, data["stats"]))]
            except TypeError as error:
                raise ValueError(f"{path}: invalid design or stats object: {error}") from error
            inputs = [path]
    except (IngestError, UnsupportedContainer, ValidationError, ValueError) as exc:
        print(f"[figure-error] {exc}", file=sys.stderr)
        return 2

    from pipeline.figure import hashes_for, run_figure

    repo_root = Path(__file__).resolve().parents[1]
    return _print_figure_summary(run_figure(sources, theme, output, hashes_for(inputs), repo_root), theme)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pipeline.cli", description="Bench2Paper analysis CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("ingest", help="sniff + schema + typed ingest -> JSON")
    pi.add_argument("file")
    pi.add_argument("--preview", type=int, default=20)
    pi.set_defaults(fn=cmd_ingest)

    ps = sub.add_parser("stats", help="run canonical ingest, design, and statistics -> JSON")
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
    except (SynthesisError, ValidationError) as exc:
        print(f"[synthesis-error] {exc}", file=sys.stderr)
        return 3
    except IngestError as exc:
        print(f"[ingest-error] {exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"[{args.cmd}-error] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
