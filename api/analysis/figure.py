"""Journal-sized plots and figure checks based on plotted data and artists."""

from dataclasses import dataclass
from math import sqrt
from pathlib import Path
from statistics import mean, stdev
from threading import Lock

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.container import ErrorbarContainer
from matplotlib.figure import Figure as MatplotlibFigure
from matplotlib.ticker import MaxNLocator

from contracts import ComplianceCheck, Decision, Figure, Stats

from .study import Study, dose_curve

_DPI = 600
_MPL_LOCK = Lock()
_COLORS = ("#0072B2", "#D55E00")
_MARKERS = ("o", "s")
_FORMATS = ("png", "svg", "pdf", "tiff")


@dataclass(frozen=True, slots=True)
class Preset:
    name: str
    width_mm: float
    height_mm: float
    minimum_pt: float


_PRESETS = {
    "nature": Preset("Nature", 89, 64, 5),
    "acs": Preset("ACS", 84, 64, 6),
    "ieee": Preset("IEEE", 89, 64, 7),
}


def _sem(values: list[float]) -> float | None:
    return stdev(values) / sqrt(len(values)) if len(values) > 1 else None


def _plate_spec(study: Study) -> dict:
    series = []
    for arm in study.labels:
        subjects = study.units[arm]
        x = sorted({time for group, _, time in study.time_cells if group == arm})
        samples = [[study.time_cells[arm, subject, time] for subject in subjects] for time in x]
        series.append({
            "label": arm,
            "x": x,
            "y": [mean(values) for values in samples],
            "sem": [_sem(values) for values in samples],
            "n": len(subjects),
        })
    return {
        "kind": "timecourse",
        "x_label": "Time (h)",
        "y_label": "Absorbance at 450 nm (AU)",
        "error_bars": "SEM across sample means at each time",
        "series": series,
    }


def _ct_spec(study: Study) -> dict:
    order = sorted(study.units[study.labels[0]])
    readings = [[study.units[label][sample] for sample in order] for label in study.labels]
    return {
        "kind": "paired",
        "x_label": "Condition",
        "y_label": "Ct (cycles)",
        "labels": study.labels,
        "error_bars": "SEM across matched samples at each condition",
        "pairs": list(zip(*readings, strict=True)),
        "mean": [mean(values) for values in readings],
        "sem": [_sem(values) for values in readings],
    }


def _dose_spec(study: Study) -> dict:
    x = list(study.dose_cells)
    y = [mean(values) for values in study.dose_cells.values()]
    positive = [(dose, point) for dose, point in zip(x, y, strict=True) if dose > 0]
    dose, signal = map(list, zip(*positive, strict=True))
    errors = [_sem(values) for values in study.dose_cells.values()]
    return {
        "kind": "dose",
        "x_label": "Concentration (µM)",
        "y_label": "Signal (AU)",
        "x": x,
        "y": y,
        "sem": errors,
        "error_bars": "SEM of readings within each concentration" if any(value is not None for value in errors) else None,
        "curve": dose_curve(dose, signal),
    }


def _short_p(p_value: float | None) -> str:
    if p_value is None:
        return "p unavailable"
    return "p < 0.001" if p_value < 0.001 else f"p = {p_value:.3g}"


def _draw_timecourse(axes, spec: dict) -> None:
    for index, series in enumerate(spec["series"]):
        color, marker = _COLORS[index], _MARKERS[index]
        axes.errorbar(
            series["x"], series["y"], yerr=series["sem"], color=color, marker=marker,
            linewidth=0.7, markersize=3.2, capsize=2, elinewidth=0.5, capthick=0.5,
            label=series["label"],
        )
    axes.legend(loc="best", frameon=False, handlelength=1.4, labelspacing=0.25)
    axes.xaxis.set_major_locator(MaxNLocator(nbins=6))


def _draw_paired(axes, spec: dict) -> None:
    for pair in spec["pairs"]:
        axes.plot([0, 1], pair, marker="o", markersize=2.2, linewidth=0.45, color="#838C93", alpha=0.68)
    axes.errorbar(
        [0, 1], spec["mean"], yerr=spec["sem"], color=_COLORS[0],
        marker="s", markersize=4, capsize=2, linewidth=0.75, elinewidth=0.6,
    )
    axes.set_xlim(-0.35, 1.35)
    axes.set_xticks([0, 1], spec["labels"])


def _draw_dose(axes, spec: dict) -> None:
    positions = spec["x"]
    if positions[0] == 0:
        first_positive = next(value for value in positions if value > 0)
        axes.set_xscale("symlog", linthresh=first_positive / 2)
    else:
        axes.set_xscale("log")
    curve = spec["curve"]
    if curve is not None:
        axes.plot(curve["x"], curve["y"], color=_COLORS[1], linestyle="--", linewidth=0.7, label="4PL fit")
    errors = spec["sem"]
    axes.plot(positions, spec["y"], marker="o", linestyle="none", color=_COLORS[0], markersize=3.1, label="Dose means")
    points_with_sem = [(x, y, error) for x, y, error in zip(positions, spec["y"], errors, strict=True) if error is not None]
    if points_with_sem:
        x, y, error = zip(*points_with_sem, strict=True)
        axes.errorbar(x, y, yerr=error, fmt="none", color=_COLORS[0], capsize=2, elinewidth=0.5)
    if curve is not None:
        axes.legend(loc="best", frameon=False, handlelength=1.4)


def _measure(plot: MatplotlibFigure, axes, preset: Preset, spec: dict) -> list[ComplianceCheck]:
    plot.canvas.draw()
    texts = [
        axes.title, axes.xaxis.label, axes.yaxis.label,
        *axes.get_xticklabels(), *axes.get_yticklabels(), *axes.texts,
    ]
    if axes.get_legend() is not None:
        texts.extend(axes.get_legend().get_texts())
    min_font = min(text.get_fontsize() for text in texts if text.get_visible() and text.get_text())
    width = float(plot.get_figwidth()) * 25.4
    has_error_bars = any(
        isinstance(container, ErrorbarContainer) and container.has_yerr for container in axes.containers
    )
    observed_units = "(" in axes.get_ylabel() and (
        spec["kind"] == "paired" or "(" in axes.get_xlabel()
    )
    return [
        ComplianceCheck("Figure width", abs(preset.width_mm - width) < 0.1, f"{width:.0f} mm ({preset.name} single-column preset)."),
        ComplianceCheck("Minimum type size", min_font >= preset.minimum_pt, f"Smallest visible label is {min_font:.0f} pt, with a {preset.minimum_pt:.0f} pt preset minimum."),
        ComplianceCheck("Axis units", observed_units, f"{axes.get_xlabel()} and {axes.get_ylabel()}."),
        ComplianceCheck("Error bars", has_error_bars and spec["error_bars"] is not None, spec["error_bars"] or "Within-dose SEM is unavailable for single readings."),
        ComplianceCheck("Raster resolution", float(plot.dpi) == _DPI, f"PNG and TIFF are exported at {_DPI} dpi."),
        ComplianceCheck("Plot framing", all(not axes.spines[name].get_visible() for name in ("top", "right")), "Top and right spines are hidden."),
    ]


def render_figure(
    study: Study, stats: Stats, filename: str, template: str, output_dir: Path, relative: str
) -> tuple[Figure, list[ComplianceCheck], list[Decision]]:
    builders = {"plate": _plate_spec, "ct": _ct_spec, "dose": _dose_spec}
    drawers = {"timecourse": _draw_timecourse, "paired": _draw_paired, "dose": _draw_dose}
    titles = {"plate": "Absorbance over time", "ct": "Matched-sample Ct", "dose": "Concentration–response"}
    preset = _PRESETS[template]
    spec = builders[study.kind](study)
    spec.update({"width_mm": preset.width_mm, "height_mm": preset.height_mm, "dpi": _DPI, "p_label": _short_p(stats.primary.p_value)})
    title = titles[study.kind]
    settings = {
        "font.family": "DejaVu Sans", "font.size": preset.minimum_pt,
        "axes.labelsize": preset.minimum_pt + 1, "axes.titlesize": preset.minimum_pt + 2,
        "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.45,
        "xtick.major.width": 0.45, "ytick.major.width": 0.45,
        "svg.hashsalt": "bench2paper-reproducible", "pdf.fonttype": 42, "axes.grid": False,
        "axes.unicode_minus": False,
    }
    artifacts = {extension: f"{relative}/figure.{extension}" for extension in _FORMATS}
    output_dir.mkdir(parents=True, exist_ok=True)
    with _MPL_LOCK, matplotlib.rc_context(settings):
        plot = MatplotlibFigure(figsize=(preset.width_mm / 25.4, preset.height_mm / 25.4), dpi=_DPI, facecolor="white")
        FigureCanvasAgg(plot)
        axes = plot.subplots()
        plot.subplots_adjust(left=0.21, right=0.95, bottom=0.22, top=0.82)
        axes.set_title(title, loc="left", fontweight="bold", pad=6)
        axes.set_title(spec["p_label"], loc="right", fontsize=preset.minimum_pt, pad=6)
        axes.set_xlabel(spec["x_label"])
        axes.set_ylabel(spec["y_label"])
        drawers[spec["kind"]](axes, spec)
        compliance = _measure(plot, axes, preset, spec)
        plot.savefig(output_dir / "figure.png", dpi=_DPI, metadata={"Software": "bench2paper"})
        plot.savefig(output_dir / "figure.svg", metadata={"Date": None, "Creator": "bench2paper"})
        plot.savefig(output_dir / "figure.pdf", metadata={"CreationDate": None, "ModDate": None, "Creator": "bench2paper"})
        plot.savefig(output_dir / "figure.tiff", dpi=_DPI, pil_kwargs={"compression": "tiff_lzw"})
        plot.clear()

    messages = [Decision("figure", f"{filename}: rendered {preset.name} exports in PNG, SVG, PDF, and TIFF.", 1.0)]
    if study.kind == "dose":
        model = "overlaid a descriptive four-parameter logistic fit" if spec["curve"] is not None else "showed dose means without a fitted curve"
        messages.append(Decision("figure", f"{filename}: {model}.", 1.0))
    return Figure(template, title, artifacts, spec), compliance, messages
