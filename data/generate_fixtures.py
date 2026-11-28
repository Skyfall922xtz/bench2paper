"""Deterministic demo-fixture generator for Bench2Paper (P1 / ingest).

Run:  python data/generate_fixtures.py [--out data] [--verify]

Every fixture is produced from a frozen seed so hashes are stable across
machines and the demo is reproducible. Both this generator and its output are
committed; never hand-edit the generated files.

Design note (pseudoreplication headline)
----------------------------------------
The locked spec's canonical example is "naive test on 24 wells gives p=0.0012;
those wells come from 6 mice; mixed model with mouse as random effect p=0.078".
For the naive test to be *more* significant than the honest one, the treatment
arm must be a BETWEEN-mouse factor and technical wells must be nested within
mouse. We therefore use 6 mice (M1-M6), 3 per arm, 4 technical wells each =
24 sample wells per timepoint sheet. (The task card's "6 x 4 x 2 = 48" would
put every mouse in both arms, i.e. a paired/within-mouse design, which makes
the honest test MORE significant and inverts the demo. We follow the spec.)
Arm effect grows with time and is ~0 at T0, so the flip is demonstrated at the
T24 endpoint. Parameters are tuned so naive p < 0.01 and mixed-model p > 0.05.
"""
from __future__ import annotations

import argparse
import io
import math
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from openpyxl import Workbook

_FIXED_TIME = (2026, 1, 1, 0, 0, 0)
_FIXED_DT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _stable_xlsx(wb: Workbook) -> bytes:
    """Serialize a workbook to byte-stable xlsx (fixed timestamps + zip dates).

    openpyxl otherwise embeds the current time in docProps/core.xml and zip
    entries, so regenerating would change the sha256. The canonical demo dataset
    must hash identically on every machine and every run.
    """
    wb.properties.creator = "bench2paper"
    wb.properties.created = _FIXED_DT
    wb.properties.modified = _FIXED_DT
    raw = io.BytesIO()
    wb.save(raw)
    out = io.BytesIO()
    with zipfile.ZipFile(raw) as src, zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:created[^>]*>).*?(</dcterms:created>)", rb"\g<1>2026-01-01T00:00:00Z\g<2>", data)
                data = re.sub(rb"(<dcterms:modified[^>]*>).*?(</dcterms:modified>)", rb"\g<1>2026-01-01T00:00:00Z\g<2>", data)
            dst.writestr(zipfile.ZipInfo(name, _FIXED_TIME), data, compress_type=zipfile.ZIP_DEFLATED)
    return out.getvalue()

SEED = 20260314
TIMEPOINTS = [0, 2, 4, 8, 24]
MICE = [f"M{i}" for i in range(1, 7)]
VEHICLE_MICE = MICE[:3]
DRUG_MICE = MICE[3:]
TECH_REPS = 4

# Signal model parameters (tuned for the pseudoreplication flip at T24).
BASE_ABS = 0.45
TIME_SLOPE = 0.015
MOUSE_SD = 0.30
TECH_SD = 0.04
ARM_EFFECT_T24 = 0.42


def _plate_wells() -> list[str]:
    """24 sample wells, row-major A1..D6."""
    return [f"{row}{col}" for row in "ABCD" for col in range(1, 7)]


def _mouse_effects(rng: np.random.Generator) -> dict[str, float]:
    return {m: float(rng.normal(0.0, MOUSE_SD)) for m in MICE}


def _arm_of(mouse: str) -> str:
    return "Vehicle" if mouse in VEHICLE_MICE else "Drug"


def build_plate(path: Path) -> None:
    rng = np.random.default_rng(SEED)
    mouse_eff = _mouse_effects(rng)
    wells = _plate_wells()
    # Map each well to (mouse, arm): 4 consecutive wells per mouse.
    well_mouse: dict[str, str] = {}
    for i, well in enumerate(wells):
        well_mouse[well] = MICE[i // TECH_REPS]

    std_conc = [0.0, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0]

    wb = Workbook()
    wb.remove(wb.active)
    for t in TIMEPOINTS:
        ws = wb.create_sheet(title=f"T{t}")
        junk = [
            "SoftMax Pro Export v6.4",
            "Operator: jchen",
            "Protocol: ELISA_450nm_kinetic",
            "Plate ID: RUN07",
            "Read at 450nm",
            "Instrument: SpectraMax i3x",
            "Date: 2026-03-14 09:22:11",
            "Temperature: 37.0 C",
        ]
        for line in junk:
            ws.append([line])
        ws.append(["Well", "Sample", "Time [h]", "Abs 450", "Arm"])

        arm_effect = ARM_EFFECT_T24 * (t / 24.0)
        base = BASE_ABS + TIME_SLOPE * t
        for well in wells:
            mouse = well_mouse[well]
            arm = _arm_of(mouse)
            eff = arm_effect if arm == "Drug" else 0.0
            val = base + mouse_eff[mouse] + eff + float(rng.normal(0.0, TECH_SD))
            val = min(4.0, max(0.02, val))
            ws.append([well, mouse, float(t), round(val, 4), arm])

        # Standard curve (row E) and blanks (row F) fill the plate realistically.
        for j, conc in enumerate(std_conc, start=1):
            abs_std = 0.04 + 3.5 * conc / (conc + 8.0) + float(rng.normal(0.0, 0.01))
            ws.append([f"E{j}", f"STD{j}", float(t), round(abs_std, 4), "Standard"])
        for j in (1, 2):
            ws.append([f"F{j}", "Blank", float(t), round(0.04 + float(rng.normal(0, 0.005)), 4), "Blank"])

    path.write_bytes(_stable_xlsx(wb))


def build_qpcr(path: Path) -> None:
    rng = np.random.default_rng(SEED + 1)
    samples = [f"S{i}" for i in range(1, 9)]
    subj = {s: float(rng.normal(0.0, 0.8)) for s in samples}
    lines = [
        "# QuantStudio 5 export v1.8",
        "# Operator: jchen",
        "# Protocol: relative_quantification",
        "# Decimal: comma",
        "Sample;Target;Ct;Condition",
    ]
    rows: list[tuple[str, str, float, str]] = []
    for s in samples:
        for cond in ("Before", "After"):
            # Housekeeping gene stable across conditions.
            ct_hk = 22.0 + subj[s] * 0.2 + float(rng.normal(0.0, 0.15))
            rows.append((s, "HPRT1", ct_hk, cond))
            # Target gene down-regulated after treatment (lower Ct).
            shift = -1.5 if cond == "After" else 0.0
            ct_g = 28.0 + subj[s] + shift + float(rng.normal(0.0, 0.15))
            rows.append((s, "GeneA", ct_g, cond))
    for s, target, ct, cond in rows:
        ct_str = f"{ct:.3f}".replace(".", ",")
        lines.append(f"{s};{target};{ct_str};{cond}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_scope(path: Path) -> None:
    rng = np.random.default_rng(SEED + 2)
    lines = [
        "PatchClamp Export v2.1",
        "Operator: amir",
        "Protocol: voltage_step",
        "Unit: mV",
        "SampleRate: 10 kHz",
        "Gain: 10 mV/mV",
        "Time [ms];Vm [mV];Im [pA]",
    ]
    dt = 0.1  # ms
    n = 2000
    for i in range(n):
        t = i * dt
        # Voltage step: -70 mV hold, +20 mV step from 50..150 ms.
        vm = -70.0 if not (50.0 <= t < 150.0) else 20.0
        vm += float(rng.normal(0.0, 0.4))
        # Current: capacitive transient at step edges + steady outward current.
        im = 0.0
        if 50.0 <= t < 52.0:
            im = -800.0 * math.exp(-(t - 50.0) / 0.6)
        elif 150.0 <= t < 152.0:
            im = 600.0 * math.exp(-(t - 150.0) / 0.6)
        elif 52.0 <= t < 150.0:
            im = 120.0
        im += float(rng.normal(0.0, 8.0))
        t_s = f"{t:.1f}".replace(".", ",")
        vm_s = f"{vm:.2f}".replace(".", ",")
        im_s = f"{im:.2f}".replace(".", ",")
        lines.append(f"{t_s};{vm_s};{im_s}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _unknown_lines(seed: int, operator: str, date: str, n_doses: int = 12, reps: int = 3) -> list[str]:
    rng = np.random.default_rng(seed)
    doses = np.logspace(-3, 2, n_doses)  # 0.001 .. 100 uM
    bottom, top, ec50, hill = 100.0, 2000.0, 1.0, 1.2
    header = [
        "# UnknownReader export v2.3",
        f"# Operator: {operator}",
        "# Protocol: dose_response",
        f"# Date: {date}",
        "# Format: whitespace-aligned",
        "well   conc_uM    signal_au",
    ]
    rows: list[str] = []
    for rep in range(reps):
        row_letter = "ABC"[rep]
        for j, conc in enumerate(doses, start=1):
            well = f"{row_letter}{j}"
            sig = bottom + (top - bottom) / (1.0 + (ec50 / conc) ** hill)
            sig += float(rng.normal(0.0, 40.0))
            rows.append(f"{well:<6}{conc:>10.4f}{sig:>12.2f}")
    return header + rows


def build_unknown(out: Path) -> None:
    (out / "unknown_a.txt").write_text(
        "\n".join(_unknown_lines(SEED + 10, "jchen", "2026-03-14")) + "\n", encoding="utf-8"
    )
    (out / "unknown_b.txt").write_text(
        "\n".join(_unknown_lines(SEED + 11, "jchen", "2026-03-15")) + "\n", encoding="utf-8"
    )
    # Held-out third file: NEVER fed to the synthesizer, only to the validator.
    (out / "unknown_holdout.txt").write_text(
        "\n".join(_unknown_lines(SEED + 12, "amir", "2026-03-16")) + "\n", encoding="utf-8"
    )


def verify_plate(path: Path) -> None:
    """Print naive vs mixed-model p at T24 to confirm the pseudorep flip."""
    try:
        import pandas as pd
        import statsmodels.formula.api as smf
        from scipy import stats
    except ImportError:
        print("[verify] scipy/statsmodels not installed; skipping")
        return
    df = pd.read_excel(path, sheet_name="T24", header=8)
    df = df[df["Arm"].isin(["Vehicle", "Drug"])].copy()
    a = df.loc[df.Arm == "Vehicle", "Abs 450"].to_numpy()
    b = df.loc[df.Arm == "Drug", "Abs 450"].to_numpy()
    t_naive, p_naive = stats.ttest_ind(a, b, equal_var=False)
    print(f"[verify] naive well-level t={t_naive:.3f} p={p_naive:.5f} (n={len(a)}+{len(b)} wells)")
    df["Arm"] = df["Arm"].astype("category")
    model = smf.mixedlm("Q('Abs 450') ~ Arm", df, groups=df["Sample"]).fit(reml=True)
    arm_keys = [k for k in model.pvalues.index if str(k).startswith("Arm[")]
    p_honest = float(model.pvalues[arm_keys[0]])
    print(f"[verify] mixed-model (mouse random effect) p={p_honest:.5f}")
    print(f"[verify] flip OK: {p_naive < 0.01 and p_honest > 0.05}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(Path(__file__).parent), help="output directory")
    ap.add_argument("--verify", action="store_true", help="print naive vs mixed p at T24")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    build_plate(out / "plate_run_07.xlsx")
    build_qpcr(out / "qpcr_ct.csv")
    build_scope(out / "scope_trace.csv")
    build_unknown(out)
    print(f"fixtures written to {out}")
    if args.verify:
        verify_plate(out / "plate_run_07.xlsx")


if __name__ == "__main__":
    main()
