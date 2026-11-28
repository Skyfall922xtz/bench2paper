"""Serve byte-for-byte copies of the canonical P1 demo inputs."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import NamedTemporaryFile

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEMO_NAMES = ("plate_run_07.xlsx", "qpcr_ct.csv", "unknown_a.txt")


def ensure_fixtures(output: Path) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    fixtures = []
    for name in DEMO_NAMES:
        data = (DATA_DIR / name).read_bytes()
        destination = output / name
        if not destination.is_file() or destination.read_bytes() != data:
            with NamedTemporaryFile(dir=output, prefix=f".{name}.", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
            try:
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
        fixtures.append(destination)
    return fixtures


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=Path(".bench2paper/fixtures"))
    for fixture in ensure_fixtures(parser.parse_args().output):
        print(fixture)
