from __future__ import annotations

from contracts import Stats


def format_pvalue_line(result: Stats) -> str:
    if result.alt is None:
        raise ValueError("A pseudoreplication comparison requires Stats.alt")
    return f"naive p={result.alt.p:.6g} | honest p={result.p:.6g}"
