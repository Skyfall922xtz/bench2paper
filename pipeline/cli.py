"""bench2paper command line.

P3 subcommand:
    python -m pipeline.cli figure --fixture demo --template nature --out out
    python -m pipeline.cli figure stats.json --template acs

P1 will register ``ingest`` / ``stats`` subcommands additively.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from contracts import Design, Stats, from_dict
from viz.themes import get_theme

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_json(path: Path) -> tuple[Design, Stats]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return from_dict(Design, data["design"]), from_dict(Stats, data["stats"])


def _load_instrument(path: Path) -> tuple[Design, Stats]:
    """Hook for P1/P2 once ingest/design/stats land on the branch.

    Until then we fail honestly rather than guessing a parse.
    """
    try:
        import ingest  # noqa: F401  (P1)
        import design  # noqa: F401  (P2)
        import stats as stats_mod  # noqa: F401  (P2)
    except ImportError:
        print(
            f"error: instrument parsing for {path.name} requires the ingest/design/stats "
            f"modules (P1/P2), which are not on this branch yet.\n"
            f"       Render the computed fixture instead:\n"
            f"         python -m pipeline.cli figure --fixture demo --template nature",
            file=sys.stderr,
        )
        raise SystemExit(2)
    # Wired by P1/P2 integration: ingest.parse -> design.infer -> stats.compute
    print("error: instrument pipeline wiring pending P1/P2 integration", file=sys.stderr)
    raise SystemExit(2)


def _fixture_sources(name: str):
    from tests.fixtures import stats_fixture as F

    if name == "plate":
        return [F.build_plate()], [F.HERE / "stats_plate.json"]
    if name == "dose":
        return [F.build_dose()], [F.HERE / "stats_dose.json"]
    return [F.build_plate(), F.build_dose()], [
        F.HERE / "stats_plate.json", F.HERE / "stats_dose.json"
    ]


def cmd_figure(args: argparse.Namespace) -> int:
    from pipeline.figure import hashes_for, run_figure

    theme = get_theme(args.template)
    if args.fixture:
        sources, input_paths = _fixture_sources(args.fixture)
    elif args.input:
        path = Path(args.input)
        if not path.exists():
            print(f"error: input not found: {path}", file=sys.stderr)
            return 2
        if path.suffix.lower() == ".json":
            sources, input_paths = [_load_json(path)], [path]
        else:
            sources, input_paths = [_load_instrument(path)], [path]
    else:
        print("error: provide an INPUT file or --fixture {plate,dose,demo}", file=sys.stderr)
        return 2

    summary = run_figure(sources, theme, args.out, hashes_for(input_paths), REPO_ROOT)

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
    parser = argparse.ArgumentParser(prog="pipeline.cli", description="bench2paper pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    fig = sub.add_parser("figure", help="render journal figures + compliance + paper + bundle")
    fig.add_argument("input", nargs="?", help="Stats JSON or instrument file (P1/P2)")
    fig.add_argument("--template", default="nature", choices=["nature", "acs", "ieee"])
    fig.add_argument("--out", default="out", help="output directory")
    fig.add_argument("--fixture", choices=["plate", "dose", "demo"],
                     help="render a computed fixture instead of an input file")
    fig.set_defaults(func=cmd_figure)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())