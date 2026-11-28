from __future__ import annotations

from dataclasses import dataclass
import math
import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats


@dataclass(frozen=True, slots=True)
class MixedModelResult:
    estimate: float
    statistic: float
    p: float
    ci: tuple[float, float]
    icc: float
    residual_sd: float
    total_sd: float
    residual_shapiro_p: float
    warnings: tuple[str, ...]
    converged: bool


def fit_mixed_model(
    frame: pd.DataFrame,
    signal: str,
    subjects: pd.Series,
    formula: str,
    effect_term: str,
) -> MixedModelResult:
    # Use statsmodels MixedLM with subject random intercepts; Pingouin is optional
    # validation only because mixed_anova requires both within- and between-subject factors.
    model_frame = frame.assign(_subject=subjects.to_numpy())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        model = smf.mixedlm(formula, model_frame, groups=model_frame["_subject"])
        fit = None
        try:
            fit = model.fit(reml=True, method="lbfgs")
        except np.linalg.LinAlgError:
            pass
        if fit is None or not fit.converged:
            try:
                candidate = model.fit(reml=True, method="lbfgs", start_params=[2.0])
                if candidate.converged:
                    fit = candidate
            except np.linalg.LinAlgError:
                pass
        if fit is None or not fit.converged:
            for method in ("bfgs", "cg"):
                try:
                    candidate = model.fit(reml=True, method=method)
                except np.linalg.LinAlgError:
                    continue
                if candidate.converged:
                    fit = candidate
                    break
        if fit is None:
            raise ValueError("Mixed model optimization failed")
    if not fit.converged:
        raise ValueError("Mixed model did not converge")
    if effect_term not in fit.params.index:
        raise ValueError(f"Effect term {effect_term!r} is absent from the fitted model")
    random_variance = float(fit.cov_re.iloc[0, 0])
    residual_variance = float(fit.scale)
    standard_error = float(fit.bse[effect_term])
    if not np.isfinite([random_variance, residual_variance, standard_error]).all() or min(random_variance, residual_variance) < 0 or standard_error <= 0:
        raise ValueError("Mixed model produced invalid variance components or standard errors")
    contrast = np.zeros(fit.k_fe)
    contrast[fit.params.index.get_loc(effect_term)] = 1.0
    tested = fit.t_test(contrast.reshape(1, -1), use_t=False)
    estimate = float(np.asarray(tested.effect).item())
    statistic = float(np.asarray(tested.tvalue).item())
    pvalue = float(np.asarray(tested.pvalue).item())
    lower, upper = np.asarray(tested.conf_int())[0]
    if not np.isfinite([estimate, statistic, pvalue, lower, upper]).all():
        raise ValueError("Mixed model produced non-fixed-effect inference")
    icc = random_variance / (random_variance + residual_variance)
    return MixedModelResult(
        estimate=estimate,
        statistic=statistic,
        p=pvalue,
        ci=(float(lower), float(upper)),
        icc=icc,
        residual_sd=math.sqrt(residual_variance),
        total_sd=math.sqrt(random_variance + residual_variance),
        residual_shapiro_p=float(stats.shapiro(fit.resid).pvalue),
        warnings=tuple(str(item.message) for item in caught),
        converged=True,
    )
