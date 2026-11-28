"""Container readers -> a uniform RawGrid of sheets/rows.

Every downstream stage (header detection, junk harvest, typing, units, roles)
works on RawGrid, so csv/tsv/xlsx/json share one code path. Cells keep their
native value where available (xlsx numbers/dates); text cells stay strings.
"""
from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import UnsupportedContainer
from .sniffer import ContainerGuess, detect_container, sniff_delimiter


@dataclass(slots=True)
class Sheet:
    name: str
    rows: list[list[Any]]


@dataclass(slots=True)
class RawGrid:
    container: str
    sheets: list[Sheet]
    delimiter: str | None = None
    encoding: str = "utf-8"
    sniff: ContainerGuess | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def primary(self) -> Sheet:
        return self.sheets[0]


def detect_encoding(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


def _trim_trailing_empty(rows: list[list[Any]]) -> list[list[Any]]:
    end = len(rows)
    while end > 0 and all(c is None or str(c).strip() == "" for c in rows[end - 1]):
        end -= 1
    return rows[:end]


def _read_text(raw: bytes, guess: ContainerGuess) -> RawGrid:
    enc = detect_encoding(raw)
    text = raw.decode(enc, errors="replace")
    lines = text.splitlines()
    delim, conf = sniff_delimiter(lines)
    rows: list[list[Any]] = []
    if delim is None:
        rows = [[ln] for ln in lines]
    elif delim == " ":
        rows = [re.split(r"\s+", ln.strip()) for ln in lines if ln.strip()]
    else:
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        rows = [list(r) for r in reader]
    rows = _trim_trailing_empty(rows)
    container = "tsv" if delim == "\t" else "csv"
    grid = RawGrid(container=container, sheets=[Sheet("data", rows)], delimiter=delim, encoding=enc, sniff=guess)
    grid.extra["delimiter_confidence"] = conf
    return grid


def _read_xlsx(path: Path, guess: ContainerGuess) -> RawGrid:
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    sheets: list[Sheet] = []
    for ws in wb.worksheets:
        rows = [[cell.value for cell in row] for row in ws.iter_rows()]
        sheets.append(Sheet(ws.title, _trim_trailing_empty(rows)))
    wb.close()
    if not sheets:
        sheets = [Sheet("Sheet1", [])]
    return RawGrid(container="xlsx", sheets=sheets, delimiter=None, encoding="utf-8", sniff=guess)


def _read_json(raw: bytes, guess: ContainerGuess) -> RawGrid:
    enc = detect_encoding(raw)
    obj = json.loads(raw.decode(enc, errors="replace"))
    records: list[dict]
    if isinstance(obj, list):
        records = [r for r in obj if isinstance(r, dict)]
    elif isinstance(obj, dict):
        for key in ("data", "records", "rows", "results"):
            if isinstance(obj.get(key), list):
                records = [r for r in obj[key] if isinstance(r, dict)]
                break
        else:
            # dict of columns -> transpose
            cols = {k: v for k, v in obj.items() if isinstance(v, list)}
            if cols:
                n = max(len(v) for v in cols.values())
                records = [{k: cols[k][i] if i < len(cols[k]) else None for k in cols} for i in range(n)]
            else:
                records = [obj]
    else:
        records = []
    headers: list[str] = []
    for rec in records:
        for k in rec:
            if k not in headers:
                headers.append(k)
    rows: list[list[Any]] = [headers] + [[rec.get(h) for h in headers] for rec in records]
    return RawGrid(container="json", sheets=[Sheet("json", rows)], delimiter=None, encoding=enc, sniff=guess)


def load_grid(path: str | Path) -> RawGrid:
    """Detect the container and read it into a RawGrid. Raises on unsupported."""
    p = Path(path)
    raw = p.read_bytes()
    guess = detect_container(raw, p.name)
    if not guess.supported:
        raise UnsupportedContainer(guess.container, "roadmap format; not parsed in this build")
    if guess.container == "xlsx":
        return _read_xlsx(p, guess)
    if guess.container == "json":
        return _read_json(raw, guess)
    return _read_text(raw, guess)
