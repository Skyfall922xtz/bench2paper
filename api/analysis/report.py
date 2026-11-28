"""Generate methods, results, and captions from the executed comparison."""

from contracts import ComplianceCheck, Decision, Figure, Report, Stats

from .study import Study


def _probability(p_value: float | None) -> str:
    if p_value is None:
        return "p unavailable"
    return "p < 0.001" if p_value < 0.001 else f"p = {p_value:.3g}"


def _result(study: Study, stats: Stats) -> str:
    primary = stats.primary
    p_value = _probability(primary.p_value)
    if study.kind == "dose":
        statistic = f"Spearman ρ = {primary.statistic:.3g}, {p_value}" if primary.statistic is not None else p_value
        return f"The exploratory association across {primary.n} positive dose levels was {statistic}."
    first, second = study.labels
    scale = "AU" if study.kind == "plate" else "cycles"
    interval = (
        f" (95% CI {primary.ci[0]:.3g} to {primary.ci[1]:.3g} {scale})"
        if primary.ci is not None else ""
    )
    test = f", t = {primary.statistic:.3g}" if primary.statistic is not None else ""
    degrees = f" with {primary.df:.4g} degrees of freedom" if primary.df is not None else ""
    result = f"Mean {second} minus {first} was {primary.estimate:.3g} {scale}{interval}{test}{degrees}, {p_value}."
    if stats.alt is not None:
        result += f" The illustrative well-level test yielded {_probability(stats.alt.p_value)} from {stats.alt.n} well readings."
    return result


def make_report(
    study: Study, stats: Stats, figure: Figure, figure_checks: list[ComplianceCheck], filename: str
) -> tuple[Report, Decision]:
    replication = study.design.replication
    if study.kind == "plate":
        methods = (
            "Absorbance at 450 nm was averaged across technical wells within each sample, arm, and time point. "
            "Sample means weighted every observed time point equally. "
            f"{replication.independent_n} biological samples entered a two-sided {stats.primary.test.lower()}. "
            "The estimand is the difference in the observed-time average between arms."
        )
        caption = (
            "Absorbance by time and arm. Points show the mean of sample-level measurements. "
            f"Error bars show SEM across samples at each time (n = {replication.independent_n} biological samples total)."
        )
    elif study.kind == "ct":
        target = study.design.factors["Target"][0]
        methods = (
            f"Ct measurements of {target} were averaged within sample and condition. "
            f"Two conditions were compared using a two-sided paired t-test on {replication.independent_n} exactly matched sample IDs. "
            "The outcome is Ct in cycles."
        )
        caption = (
            "Each thin line connects a matched sample. The square markers show condition means. "
            f"Error bars show SEM across the matched samples (n = {replication.independent_n} matched samples)."
        )
    else:
        methods = (
            "Signal readings were averaged at each concentration. "
            f"A two-sided exploratory Spearman rank correlation used {replication.independent_n} positive dose levels. "
            "The table did not identify biological replicates."
        )
        if figure.spec["curve"] is not None:
            methods += " The four-parameter logistic curve was fit descriptively by least squares on log concentration."
        caption = (
            f"Each point shows a concentration mean (n = {replication.independent_n} positive dose levels in the rank comparison)."
        )
        if figure.spec["error_bars"] is not None:
            caption += " Error bars show SEM across readings within each concentration."
        if figure.spec["curve"] is not None:
            caption += " The dashed line is a descriptive four-parameter logistic fit."

    checks = [
        *figure_checks,
        ComplianceCheck("Analysis unit in caption", f"n = {replication.independent_n}" in caption, f"n = {replication.independent_n} {replication.unit} units."),
    ]
    passed = sum(check.passed for check in checks)
    decision = Decision("paper", f"{filename}: generated methods, results, and caption. {passed}/{len(checks)} implemented preset checks passed.", 1.0)
    return Report(methods, _result(study, stats), caption, checks), decision
