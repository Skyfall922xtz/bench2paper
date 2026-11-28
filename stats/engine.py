from __future__ import annotations

from dataclasses import replace

import pandas as pd

from contracts import Design, Ingest, SelfTests, Stats
from design.infer import infer_design
from stats.selector import build_plate_payload, pseudoreplication_comparison, select_test
from stats.selftest import run_self_tests
from qc.metrics import qc_metrics


def analyze_ingest(
    ingest: Ingest,
    endpoint: float | str | None = None,
    signal: str | None = None,
    qc_options: dict | None = None,
) -> tuple[Design, Stats]:
    frame = pd.DataFrame.from_records(ingest.records)
    source_frame = frame.copy()
    signals = [column.name for column in ingest.columns if column.role == "signal"]
    if signal is None:
        if len(signals) != 1:
            raise ValueError(f"{ingest.path}: choose a signal column from {signals} in the job configuration.")
        signal = signals[0]
    if signal not in signals:
        raise ValueError(f"{ingest.path}: signal must be one of {signals}.")
    time_col = next((column.name for column in ingest.columns if column.role == "time"), None)
    if endpoint is not None:
        if time_col is None or time_col not in frame:
            raise ValueError("Endpoint selection requires a time column")
        times = pd.to_numeric(frame[time_col], errors="coerce")
        try:
            selected = times == float(endpoint)
        except (TypeError, ValueError):
            selected = frame[time_col].astype(str) == str(endpoint)
        frame = frame.loc[selected].copy()
        if frame.empty:
            raise ValueError(f"Endpoint {endpoint!r} has no sample rows")

    study = frame
    factors = [column.name for column in ingest.columns if column.role == "factor"]
    for factor in factors:
        if factor in study:
            labels = study[factor].astype(str).str.casefold()
            study = study.loc[~labels.isin({"standard", "blank", "positive", "negative"})].copy()
    if study.empty:
        raise ValueError("No study-arm rows remain after control filtering")

    design = infer_design(study, ingest.columns, signal)
    if design.test_family == "mixedlm" and design.replication.level == "technical" and len(design.factors) == 1:
        result = pseudoreplication_comparison(study, design, signal)
    else:
        result = select_test(study, design, signal)
    plate = build_plate_payload(frame, design, signal)
    result = replace(result, plate=plate)
    if result.alt is not None:
        result = replace(result, alt=replace(result.alt, plate=plate))
    if design.dose_col:
        dose_column = next(column for column in ingest.columns if column.name == design.dose_col)
        result = replace(result, dose_unit=dose_column.unit)
    if qc_options is not None:
        missing = {"saturation_threshold", "expected_wells"} - set(qc_options)
        if missing:
            raise ValueError(f"QC options missing: {sorted(missing)}")
        factor = next(iter(design.factors), None)
        well_col = next((column.name for column in ingest.columns if column.role == "well"), None)
        if factor is None or well_col is None:
            raise ValueError("QC requires factor and well columns")
        options = {
            "positive_label": "Standard",
            "negative_label": "Blank",
            "vehicle_label": "Vehicle",
            "group_col": factor,
            "time_col": time_col,
            "well_col": well_col,
            **qc_options,
        }
        result = replace(result, qc=qc_metrics(source_frame, signal, **options))
    self_tests = run_self_tests()
    if self_tests.failed:
        raise ValueError(f"Statistics self-test gate failed: {', '.join(self_tests.failed)}")
    result = replace(result, self_tests=SelfTests(passed=self_tests.passed, total=self_tests.total))
    return design, result
