"""Read instrument exports without guessing an unsupported experimental design."""

import csv
import io
import re
import zipfile
from math import isfinite
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from contracts import Cell, Column, Decision, Ingest


class AnalysisError(ValueError):
    """An input can be corrected and resubmitted by the caller."""


PLATE_COLUMNS = (
    Column("Well", "technical position", "string", confidence=1.0),
    Column("Sample", "subject", "string", confidence=1.0),
    Column("Time [h]", "time", "number", "h", 1.0),
    Column("Abs 450", "outcome", "number", "AU", 1.0),
    Column("Arm", "condition", "string", confidence=1.0),
)
CT_COLUMNS = (
    Column("Sample", "subject", "string", confidence=1.0),
    Column("Target", "target", "string", confidence=1.0),
    Column("Ct", "outcome", "number", "cycles", 1.0),
    Column("Condition", "condition", "string", confidence=1.0),
)
DOSE_COLUMNS = (
    Column("well", "position", "string", confidence=1.0),
    Column("conc_uM", "dose", "number", "µM", 1.0),
    Column("signal_au", "outcome", "number", "AU", 1.0),
)
WELL = re.compile(r"[A-H](?:[1-9]|1[0-2])", re.IGNORECASE)
TIME_SHEET = re.compile(r"T(\d+(?:\.\d+)?)", re.IGNORECASE)
REFERENCE_SAMPLE = re.compile(r"(?:std|standard|blank)(?:[\s_-]*\d+)?", re.IGNORECASE)
_MAX_ZIP_MEMBERS = 2000
_MAX_WORKBOOK_BYTES = 128 * 1024 * 1024
_MAX_SHEET_BYTES = 32 * 1024 * 1024
_MAX_SHEET_ROWS = 250
_MAX_SHEET_COLUMNS = 100
_MAX_HEADER_ROWS = 40
_MAX_TEXT_OBSERVATIONS = 25_000


def _label(value: object, name: str) -> str:
    if value is None or isinstance(value, bool) or not str(value).strip():
        raise AnalysisError(f"{name} is missing")
    return str(value).strip()


def _number(value: object, name: str) -> float:
    if value is None or isinstance(value, bool):
        raise AnalysisError(f"{name} must contain a finite number")
    try:
        numeric = float(str(value).strip().replace(",", "."))
    except (ValueError, OverflowError) as error:
        raise AnalysisError(f"{name} must contain a finite number") from error
    if not isfinite(numeric):
        raise AnalysisError(f"{name} must contain a finite number")
    return numeric


def _header_key(value: object) -> str:
    if value is None:
        return ""
    normalized = str(value).strip().casefold().replace("µ", "u").replace("μ", "u")
    return re.sub(r"[^a-z0-9]", "", normalized)


def _column_positions(header: list | tuple, columns: tuple[Column, ...]) -> list[int] | None:
    normalized = [_header_key(cell) for cell in header]
    names = [_header_key(column.name) for column in columns]
    if not all(name in normalized for name in names):
        return None
    if any(normalized.count(name) > 1 for name in names):
        raise AnalysisError("The data header has duplicate required columns")
    return [normalized.index(name) for name in names]


def _fields(row: list | tuple, positions: list[int]) -> list:
    return [row[index] if index < len(row) else None for index in positions]


def _plate(path: Path) -> Ingest:
    try:
        with zipfile.ZipFile(path) as package:
            members = package.infolist()
            if len(members) > _MAX_ZIP_MEMBERS or sum(member.file_size for member in members) > _MAX_WORKBOOK_BYTES:
                raise AnalysisError("The XLSX archive exceeds the supported expanded workbook size")
            if any(member.file_size > _MAX_SHEET_BYTES for member in members):
                raise AnalysisError("An XLSX part exceeds the supported expanded sheet size")
        workbook = load_workbook(path, data_only=True, read_only=True)
    except AnalysisError:
        raise
    except (InvalidFileException, OSError, ValueError, zipfile.BadZipFile, KeyError) as error:
        raise AnalysisError("The workbook could not be read as an XLSX export") from error

    observations: list[dict[str, Cell]] = []
    raw_metadata: dict[str, list[str]] = {}
    skipped = 0
    try:
        timed = [sheet for sheet in workbook.worksheets if TIME_SHEET.fullmatch(sheet.title)]
        for sheet in timed or workbook.worksheets:
            if (sheet.max_row or 0) > _MAX_SHEET_ROWS or (sheet.max_column or 0) > _MAX_SHEET_COLUMNS:
                raise AnalysisError(f"Worksheet {sheet.title} exceeds the supported plate dimensions")
            metadata = []
            positions = None
            seen: set[str] = set()
            time_match = TIME_SHEET.fullmatch(sheet.title)
            sheet_time = float(time_match[1]) if time_match else None
            row_limit = min(sheet.max_row or _MAX_SHEET_ROWS + 1, _MAX_SHEET_ROWS + 1)
            column_limit = min(sheet.max_column or _MAX_SHEET_COLUMNS, _MAX_SHEET_COLUMNS)
            rows = sheet.iter_rows(max_row=row_limit, max_col=column_limit, values_only=True)
            for line, row in enumerate(rows, start=1):
                if line > _MAX_SHEET_ROWS and any(cell is not None for cell in row):
                    raise AnalysisError(f"Worksheet {sheet.title} exceeds the supported plate row count")
                if positions is None:
                    positions = _column_positions(row, PLATE_COLUMNS)
                    if positions is None:
                        if line >= _MAX_HEADER_ROWS:
                            break
                        labels = [str(cell) for cell in row if cell is not None and str(cell).strip()]
                        if labels:
                            metadata.append(" | ".join(labels))
                    continue
                well, sample, time, absorbance, arm = _fields(row, positions)
                if all(value is None or not str(value).strip() for value in (well, sample, absorbance, arm)):
                    continue
                if sample is None and arm is None:
                    skipped += 1
                    continue
                reference = sample is not None and REFERENCE_SAMPLE.fullmatch(str(sample).strip())
                if reference and (not arm or REFERENCE_SAMPLE.fullmatch(str(arm).strip())):
                    skipped += 1
                    continue

                try:
                    well = _label(well, "Well").upper()
                    if not WELL.fullmatch(well):
                        raise AnalysisError("Well must be between A1 and H12")
                    if well in seen:
                        raise AnalysisError(f"Well {well} is repeated on the same plate")
                    time = sheet_time if time is None else _number(time, "Time [h]")
                    if time is None or time < 0:
                        raise AnalysisError("Time [h] must be nonnegative")
                    if sheet_time is not None and abs(time - sheet_time) > 1e-8:
                        raise AnalysisError("Time [h] disagrees with the time-coded worksheet name")
                    observations.append({
                        "Well": well,
                        "Sample": _label(sample, "Sample"),
                        "Time [h]": time,
                        "Abs 450": _number(absorbance, "Abs 450"),
                        "Arm": _label(arm, "Arm"),
                    })
                    seen.add(well)
                except AnalysisError as error:
                    raise AnalysisError(f"Worksheet {sheet.title}, row {line}: {error}") from error

            if positions is None:
                raise AnalysisError(f"Worksheet {sheet.title} is missing the required SoftMax header")
            if not seen:
                raise AnalysisError(f"Worksheet {sheet.title} has no measured study wells")
            raw_metadata[sheet.title] = metadata
    finally:
        workbook.close()

    decisions = [
        Decision("ingest", f"{path.name}: recognized SoftMax headers on {len(raw_metadata)} worksheet(s).", 1.0),
        Decision("schema", f"{path.name}: read time in hours, absorbance at 450 nm, and explicit sample/arm identifiers.", 1.0),
    ]
    if skipped:
        decisions.append(Decision("ingest", f"{path.name}: omitted {skipped} wells without study sample/arm labels.", 1.0))
    if timed and len(timed) != len(workbook.worksheets):
        decisions.append(Decision("ingest", f"{path.name}: used the time-coded study worksheets.", 1.0))
    return Ingest(path.name, "SoftMax workbook", list(PLATE_COLUMNS), observations, raw_metadata, decisions)


def _tokens(line: str, delimiter: str | None) -> list[str]:
    if delimiter is None:
        return line.split()
    return next(csv.reader([line], delimiter=delimiter, strict=True))


def _text_layout(lines: list[str]) -> tuple[int, str | None, list[int], tuple[Column, ...]]:
    for index, line in enumerate(lines[:_MAX_HEADER_ROWS]):
        if not line.strip():
            continue
        for delimiter in (";", "\t", ",", None):
            try:
                tokens = _tokens(line, delimiter)
            except csv.Error:
                continue
            for columns in (CT_COLUMNS, DOSE_COLUMNS):
                positions = _column_positions(tokens, columns)
                if positions is not None:
                    return index, delimiter, positions, columns
    raise AnalysisError("Unsupported text schema. Expected Sample/Target/Ct/Condition or well/conc_uM/signal_au")


def _text(path: Path) -> Ingest:
    try:
        contents = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        contents = path.read_text(encoding="cp1252")
    if "\x00" in contents:
        raise AnalysisError("The input contains binary data")
    lines = contents.splitlines()
    header_index, delimiter, positions, columns = _text_layout(lines)
    data = io.StringIO("\n".join(lines[header_index + 1 :]))
    rows = csv.reader(data, delimiter=delimiter, strict=True) if delimiter else map(str.split, data)
    observations: list[dict[str, Cell]] = []
    raw_metadata = {path.name: [line for line in lines[:header_index] if line.strip()]}
    qpcr = columns is CT_COLUMNS
    adapter = "Paired Ct table" if qpcr else "Dose response table"

    try:
        for row in rows:
            if not any(cell.strip() for cell in row):
                continue
            if len(observations) >= _MAX_TEXT_OBSERVATIONS:
                raise AnalysisError(f"Text tables support at most {_MAX_TEXT_OBSERVATIONS:,} observations")
            fields = _fields(row, positions)
            if qpcr:
                sample, target, ct, condition = fields
                ct = _number(ct, "Ct")
                if ct < 0:
                    raise AnalysisError("Ct must be nonnegative")
                observations.append({
                    "Sample": _label(sample, "Sample"),
                    "Target": _label(target, "Target"),
                    "Ct": ct,
                    "Condition": _label(condition, "Condition"),
                })
            else:
                well, concentration, signal = fields
                concentration = _number(concentration, "conc_uM")
                if concentration < 0:
                    raise AnalysisError("conc_uM must be nonnegative")
                observations.append({
                    "well": _label(well, "well"),
                    "conc_uM": concentration,
                    "signal_au": _number(signal, "signal_au"),
                })
    except (AnalysisError, csv.Error) as error:
        raise AnalysisError(f"Data record {len(observations) + 1}: {error}") from error
    if not observations:
        raise AnalysisError("The header is present but the table has no observations")

    layout = {";": "semicolon", "\t": "tab", ",": "comma", None: "whitespace"}[delimiter]
    schema = "identified matched samples, targets, and Ct in cycles" if qpcr else "identified dose in µM and signal in AU"
    decisions = [
        Decision("ingest", f"{path.name}: recognized a {layout}-delimited {adapter.lower()}.", 1.0),
        Decision("schema", f"{path.name}: {schema}.", 1.0),
    ]
    return Ingest(path.name, adapter, list(columns), observations, raw_metadata, decisions)


def read_input(path: Path) -> Ingest:
    suffix = path.suffix.casefold()
    try:
        if suffix == ".xlsx":
            return _plate(path)
        if suffix in {".csv", ".tsv", ".txt", ".dat"}:
            return _text(path)
        raise AnalysisError("Unsupported file format. Use a SoftMax XLSX, Ct CSV, or tabular dose export")
    except AnalysisError as error:
        raise AnalysisError(f"{path.name}: {error}") from error
    except (OSError, UnicodeError) as error:
        raise AnalysisError(f"{path.name}: could not read the instrument export") from error
