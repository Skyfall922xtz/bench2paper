"""Container detection by magic bytes + delimiter sniffing (Tier 2 front door).

Detection is deterministic and confidence-scored. Recognized-but-unsupported
containers (hdf5/mat/tdms) are reported honestly rather than mis-parsed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Magic-byte signatures. Order matters: check specific signatures before text.
_MAGIC: list[tuple[str, bytes, int]] = [
    ("xlsx", b"PK\x03\x04", 0),          # zip container (xlsx/docx/...)
    ("hdf5", b"\x89HDF\r\n\x1a\n", 0),
    ("mat", b"MATLAB 5.0 MAT-file", 0),
    ("tdms", b"TDSm", 0),
]

_TEXT_DELIMITERS = [",", ";", "\t", "|"]


@dataclass(slots=True)
class ContainerGuess:
    container: str          # csv | tsv | xlsx | json | hdf5 | mat | tdms
    confidence: float
    detail: str
    supported: bool


def detect_container(raw: bytes, filename: str = "") -> ContainerGuess:
    """Identify the container family from magic bytes, falling back to text."""
    for label, sig, offset in _MAGIC:
        if raw[offset:offset + len(sig)] == sig:
            if label == "xlsx":
                # A zip is not necessarily xlsx; confirm via extension/content.
                if filename.lower().endswith((".xlsx", ".xlsm")) or b"xl/workbook.xml" in raw[:4096] or b"[Content_Types].xml" in raw[:4096]:
                    return ContainerGuess("xlsx", 0.99, "zip/xlsx magic", True)
                return ContainerGuess("xlsx", 0.5, "zip magic, unconfirmed xlsx", True)
            supported = False  # hdf5/mat/tdms recognized, not supported this build
            return ContainerGuess(label, 0.99, f"{label} magic bytes", supported)

    stripped = raw.lstrip(b"\xef\xbb\xbf\xff\xfe\xfe\xff \t\r\n")
    if stripped[:1] in (b"{", b"["):
        return ContainerGuess("json", 0.9, "leading JSON brace/bracket", True)

    # Otherwise treat as delimited text; delimiter decided by sniff_delimiter.
    return ContainerGuess("csv", 0.6, "text fallback", True)


def sniff_delimiter(lines: list[str]) -> tuple[str | None, float]:
    """Score candidate delimiters over the first rows by field-count consistency.

    Returns (delimiter, confidence). ``" "`` denotes whitespace-aligned columns.
    ``None`` means a single-column file.
    """
    sample = [ln for ln in lines if ln.strip()][:30]
    if not sample:
        return None, 0.0

    best: tuple[str | None, float] = (None, 0.0)
    best_score = 0.0
    candidates: list[tuple[str, list[list[str]]]] = []
    for delim in _TEXT_DELIMITERS:
        candidates.append((delim, [ln.split(delim) for ln in sample]))
    candidates.append((" ", [re.split(r"\s+", ln.strip()) for ln in sample]))

    for delim, rows in candidates:
        counts = [len(r) for r in rows if r and any(c.strip() for c in r)]
        if not counts:
            continue
        modal = max(set(counts), key=counts.count)
        if modal < 2:
            continue
        consistency = counts.count(modal) / len(counts)
        # Prefer richer, consistent splits; cap width influence.
        score = consistency * (1.0 + 0.1 * min(modal, 12))
        # Explicit delimiters beat whitespace on ties.
        if delim == " ":
            score *= 0.95
        if delim == ",":
            # Locale guard: if comma-split fields frequently contain ';' or tab,
            # the comma is a decimal mark inside a semicolon/tab export, not the
            # separator (e.g. patch-clamp/qPCR comma-decimal traces).
            inner = sum(1 for r in rows for c in r if ";" in c or "\t" in c)
            total = sum(len(r) for r in rows) or 1
            if inner / total > 0.3:
                score *= 0.1
        # Compare score-to-score (best[1] holds consistency, not score).
        if score > best_score:
            best_score = score
            best = (delim, round(min(consistency, 1.0), 4))
    return best


def looks_like_junk(line: str) -> bool:
    """Heuristic: instrument metadata / title rows (Key: Value, comments, titles)."""
    s = line.strip()
    if not s:
        return True
    if s.startswith("#"):
        return True
    if re.match(r"^[A-Za-z][A-Za-z0-9 _/\-]{0,40}:\s*\S", s):
        return True
    if re.match(r"^[A-Za-z][A-Za-z0-9 _/\-]{0,40}=\s*\S", s):
        return True
    return False
