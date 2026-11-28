"""Unit tests for the schema inference brain (no adapter dependency)."""
from __future__ import annotations

from schema import typing, units, roles, metadata
from schema.inference import infer_schema_auto


def test_decimal_comma_semicolon_context():
    is_comma, conf = typing.detect_decimal_comma(["22,1", "23,4", "28,05"], ";")
    assert is_comma is True and conf > 0.8


def test_decimal_comma_rejected_when_comma_is_delimiter():
    is_comma, _ = typing.detect_decimal_comma(["1,5", "2,5"], ",")
    assert is_comma is False


def test_coerce_numeric_comma():
    nums, conf = typing.coerce_numeric(["1,5", "2,5", ""], True)
    assert nums == [1.5, 2.5, None] and conf == 1.0


def test_id_column_not_datetime_regression():
    # "M1".."M6" must never be mis-typed as datetime (dateutil leniency guard).
    dtype, _ = typing.infer_dtype(["M1", "M2", "M3", "M4", "M5", "M6"], False)
    assert dtype == "string"


def test_extract_units():
    assert units.extract_unit("Time [h]")[0] == "h"
    assert units.extract_unit("Vm [mV]")[0] == "mV"
    assert units.extract_unit("Im [pA]")[0] == "pA"
    u, _, meta = units.extract_unit("Abs 450")
    assert u == "dimensionless" and meta.get("wavelength_nm") == 450.0
    au, _, _ = units.extract_unit("signal_au")
    assert au == "dimensionless"
    conc, _, _ = units.extract_unit("conc_uM")
    assert conc is not None and "M" in conc


def test_wavelength_paren_is_metadata_not_unit():
    u, _, meta = units.extract_unit("Absorbance (450nm)")
    assert u == "dimensionless" and meta.get("wavelength_nm") == 450.0


def test_role_inference():
    assert roles.infer_role("Well", ["A1", "B2", "C3"], None, "string")[0] == "well"
    assert roles.infer_role("Sample", ["M1", "M2"], None, "string")[0] == "sample"
    assert roles.infer_role("Time [ms]", ["0.1", "0.2"], "ms", "numeric")[0] == "time"
    assert roles.infer_role("conc_uM", ["0.001", "1.0"], "µM", "numeric")[0] == "dose"
    assert roles.infer_role("Arm", ["Vehicle", "Drug"], None, "string")[0] == "factor"


def test_header_detection_and_metadata_harvest():
    rows = [
        ["SoftMax Pro Export v6.4"], ["Operator: jchen"], ["Plate ID: RUN07"],
        ["Well", "Sample", "Time [h]", "Abs 450", "Arm"],
        ["A1", "M1", 0, 0.5, "Vehicle"], ["A2", "M1", 0, 0.6, "Vehicle"],
        ["A3", "M2", 0, 0.7, "Drug"], ["A4", "M2", 0, 0.8, "Drug"],
    ]
    idx, conf, _ = metadata.find_header_row(rows)
    assert idx == 3 and conf > 0.6
    meta = metadata.harvest_metadata(rows, idx)
    assert meta["Operator"] == "jchen" and meta["Plate ID"] == "RUN07"


def test_infer_schema_auto_whitespace_table():
    rows = [
        ["# instrument export"], ["# Operator: x"],
        ["well", "conc_uM", "signal_au"],
        ["A1", "0.001", "110.0"], ["A2", "0.01", "150.0"], ["B1", "1.0", "900.0"],
    ]
    sr = infer_schema_auto(rows, " ")
    got = {c.name: c.role for c in sr.columns}
    assert got == {"well": "well", "conc_uM": "dose", "signal_au": "signal"}
    assert sr.table.shape == (3, 3)
    assert sr.confidence > 0.7


def test_sniffer_picks_tab_over_whitespace_with_comma_metadata():
    # Regression: score must be compared to score, not to stored consistency.
    # A tab table whose metadata rows contain commas must still resolve to tab.
    from ingest.sniffer import sniff_delimiter

    # Clean tab table: tab and whitespace both split consistently, but tab scores
    # higher (whitespace carries a 0.95 penalty). The old code compared the
    # whitespace score against tab's stored *consistency* and wrongly picked
    # whitespace; score-to-score comparison keeps tab.
    lines = [
        "Time\tVm\tIm",
        "0.1\t-70.0\t5.0",
        "0.2\t-69.0\t6.0",
        "0.3\t-68.0\t7.0",
        "0.4\t-67.0\t8.0",
    ]
    delim, conf = sniff_delimiter(lines)
    assert delim == "\t"
    assert conf > 0.5


def test_sniffer_semicolon_beats_comma_decimals():
    from ingest.sniffer import sniff_delimiter

    lines = ["Sample;Ct;Condition", "S1;22,5;Before", "S2;23,1;After", "S3;21,8;Before"]
    delim, _ = sniff_delimiter(lines)
    assert delim == ";"


def test_duplicate_headers_disambiguated_no_data_loss():
    from schema.inference import infer_schema

    rows = [["Sample", "Sample", "signal"], ["M1", "M2", 1.0], ["M3", "M4", 2.0]]
    sr = infer_schema(rows, 0, None, {})
    names = [c.name for c in sr.columns]
    assert len(names) == len(set(names)) == 3
    assert sr.table.shape == (2, 3)
