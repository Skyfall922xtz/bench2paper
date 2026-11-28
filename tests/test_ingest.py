"""Golden ingest assertions per demo fixture (Tier 1 + Tier 2)."""
from __future__ import annotations

import pytest

from ingest import ingest_file
from ingest.errors import UnsupportedContainer
from ingest.containers import load_grid
from tests.conftest import DATA


def _roles(ing):
    return {c.name: c.role for c in ing.columns}


def test_plate_softmax_typed():
    ing = ingest_file(DATA / "plate_run_07.xlsx")
    assert ing.adapter_id == "plate_softmax_v1"
    assert ing.container == "xlsx"
    assert ing.row_count == 170  # 5 sheets x 34 rows
    assert _roles(ing) == {"Well": "well", "Sample": "sample", "Time [h]": "time", "Abs 450": "signal", "Arm": "factor"}
    assert ing.confidence >= 0.9
    # Junk metadata harvested, never discarded.
    assert ing.raw_metadata.get("Operator") == "jchen"
    assert ing.raw_metadata.get("Plate ID") == "RUN07"
    # Standards and blanks retained for downstream design/QC.
    assert {r["Arm"] for r in ing.records} >= {"Vehicle", "Drug", "Standard", "Blank"}
    assert ing.decisions


def test_qpcr_typed_comma_decimals():
    ing = ingest_file(DATA / "qpcr_ct.csv")
    assert ing.adapter_id == "qpcr_csv_v1"
    assert ing.row_count == 32
    assert _roles(ing) == {"Sample": "sample", "Target": "factor", "Ct": "signal", "Condition": "factor"}
    # Comma decimals coerced to real floats in the 20-30 Ct range.
    ct = [r["Ct"] for r in ing.records if r["Ct"] is not None]
    assert ct and all(15 <= v <= 40 for v in ct)
    assert any("paired" in d.what.lower() for d in ing.decisions)


def test_scope_typed_units():
    ing = ingest_file(DATA / "scope_trace.csv")
    assert ing.adapter_id == "scope_csv_v1"
    assert ing.row_count == 2000
    assert _roles(ing) == {"Time [ms]": "time", "Vm [mV]": "signal", "Im [pA]": "signal"}
    units = {c.name: c.unit for c in ing.columns}
    assert units == {"Time [ms]": "ms", "Vm [mV]": "mV", "Im [pA]": "pA"}


def test_unknown_generic_tier2():
    ing = ingest_file(DATA / "unknown_a.txt")
    assert ing.adapter_id == "generic_v1"
    assert ing.row_count == 36 and len(ing.columns) == 3
    assert _roles(ing) == {"well": "well", "conc_uM": "dose", "signal_au": "signal"}
    assert ing.raw_metadata.get("Operator") == "jchen"
    assert ing.confidence > 0.8


def test_every_column_has_confidence_and_decisions_logged():
    for name in ["plate_run_07.xlsx", "qpcr_ct.csv", "scope_trace.csv", "unknown_a.txt"]:
        ing = ingest_file(DATA / name)
        assert all(0.0 <= c.confidence <= 1.0 for c in ing.columns)
        assert ing.decisions and all(d.stage for d in ing.decisions)


def test_unsupported_container_recognized_not_misparsed(tmp_path):
    p = tmp_path / "trace.h5"
    p.write_bytes(b"\x89HDF\r\n\x1a\n" + b"\x00" * 64)
    with pytest.raises(UnsupportedContainer):
        load_grid(p)


def test_sha256_stable():
    from ingest import file_sha256

    a = file_sha256(DATA / "unknown_a.txt")
    b = file_sha256(DATA / "unknown_a.txt")
    assert a == b and len(a) == 64
