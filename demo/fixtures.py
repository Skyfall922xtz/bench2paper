"""Create byte-stable, synthetic inputs for the three demo data formats."""

import argparse
import io
import math
import os
import random
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

DEMO_NAMES = ("plate_run_07.xlsx", "qpcr_ct.csv", "unknown_a.txt")
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def plate_bytes() -> bytes:
    from openpyxl import Workbook

    random_source = random.Random(92)
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.creator = "bench2paper"
    workbook.properties.title = "Synthetic plate reader example"
    workbook.properties.created = datetime(2026, 1, 1, tzinfo=timezone.utc)
    offsets = (-0.055, -0.024, 0.012, 0.048, 0.081, 0.112)
    baseline = (-0.01, 0.014, -0.013, 0.017, -0.005, 0.009)
    for hour in (0, 2, 4, 8, 24):
        sheet = workbook.create_sheet(f"T{hour}")
        for metadata in (
            "Operator: Synthetic fixture",
            "Protocol: Optical density demo",
            f"Plate ID: PLT-T{hour:02d}",
            "Read at 450nm",
            "Units: absorbance",
            "Instrument: simulated plate reader",
            "Technical wells: 4 per mouse and arm",
            "Data: synthetic training example",
        ):
            sheet.append([metadata])
        sheet.append(["Well", "Sample", "Time [h]", "Abs 450", "Arm"])
        for group, arm in enumerate(("Control", "Treatment")):
            for subject, treatment_offset in enumerate(offsets):
                for replicate in range(4):
                    index = group * 24 + subject * 4 + replicate
                    well = f"{chr(65 + index // 12)}{index % 12 + 1}"
                    signal = 0.31 + 0.032 * math.log1p(hour) + baseline[subject]
                    signal += group * treatment_offset + random_source.gauss(0, 0.003)
                    sheet.append([well, f"M{subject + 1}", hour, round(signal, 5), arm])
        sheet.freeze_panes = "A10"
    raw = io.BytesIO()
    workbook.save(raw)
    stable = io.BytesIO()
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(stable, "w", compression=zipfile.ZIP_DEFLATED) as output:
        for name in source.namelist():
            data = source.read(name)
            if name == "docProps/core.xml":
                data = re.sub(
                    rb"(<dcterms:modified[^>]*>).*?(</dcterms:modified>)",
                    rb"\g<1>2026-01-01T00:00:00Z\g<2>",
                    data,
                )
            output.writestr(zipfile.ZipInfo(name, FIXED_TIME), data, compress_type=zipfile.ZIP_DEFLATED)
    return stable.getvalue()


def ct_bytes() -> bytes:
    rows = ["Sample;Target;Ct;Condition"]
    offsets = (-0.9, -0.4, -1.2, -0.7, -1.3, -0.2, -0.5, -1.0)
    for index, difference in enumerate(offsets, 1):
        initial = 25.4 + 0.37 * (index % 5) + 0.09 * index
        for condition, ct in (("Baseline", initial), ("Follow-up", initial + difference)):
            rows.append(f"S{index:02d};DemoTarget;{ct:.3f};{condition}".replace(".", ","))
    return ("\n".join(rows) + "\n").encode("utf-8")


def dose_bytes() -> bytes:
    rows = [
        "# SIGNAL PROCESSOR v7", "# SID: CAL-0001", "# MODE 3 / EXTERNAL",
        "# A.U. FROM CHANNEL X", "# CALIBRATION TRACE", "well   conc_uM   signal_au",
    ]
    random_source = random.Random(717)
    for dose_index, concentration in enumerate((0.125, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64, 128, 256)):
        for replicate in range(3):
            index = dose_index * 3 + replicate
            well = f"{chr(65 + index // 12)}{index % 12 + 1}"
            signal = 0.11 + 1.25 / (1 + (9.5 / concentration) ** 1.2) + random_source.gauss(0, 0.014)
            rows.append(f"{well:5}  {concentration:8g}  {signal:10.5f}")
    return ("\n".join(rows) + "\n").encode("utf-8")


def ensure_fixtures(output: Path) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, generate in zip(DEMO_NAMES, (plate_bytes, ct_bytes, dose_bytes), strict=True):
        data = generate()
        path = output / name
        if not path.is_file() or path.read_bytes() != data:
            temporary = output / f".{name}.{os.getpid()}.tmp"
            temporary.write_bytes(data)
            temporary.replace(path)
        paths.append(path)
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path, default=Path(".bench2paper/fixtures"))
    for fixture in ensure_fixtures(parser.parse_args().output):
        print(fixture)
