import { displayLabel, formatCount, formatMeasure, formatPValue } from "../model";
import type { Stats } from "../model";

import { useLanguage } from "../language";
function ComparisonCard({ stats, heading, primary, showProbability }: {
  stats: Stats | null;
  heading: string;
  primary?: boolean;
  showProbability: boolean;
}) {
  const { t } = useLanguage();
  return (
    <div className={`comparison-card ${primary ? "comparison-primary" : ""}`}>
      <h4>{t(heading)}</h4>
      {stats ? (
        <>
          {showProbability ? (
            <p className="p-value">{stats.p === null ? t("p unavailable") : <><span>p</span> = {formatPValue(stats.p)}</>}</p>
          ) : null}
          <p className="comparison-test">{t(stats.test)}</p>
          <dl className="comparison-details">
            <div><dt>{t("Sample size")}</dt><dd>{formatCount(stats.n_used)}</dd></div>
            {stats.statistic !== null ? <div><dt>{t("Statistic")}</dt><dd>{formatMeasure(stats.statistic)}</dd></div> : null}
            {stats.df.length ? <div><dt>{t("Degrees of freedom")}</dt><dd>{stats.df.map(formatMeasure).join(", ")}</dd></div> : null}
            {stats.effect_name && stats.effect_size !== null ? (
              <div><dt>{t(stats.effect_name)}</dt><dd>{formatMeasure(stats.effect_size)}</dd></div>
            ) : null}
            {stats.ci ? <div><dt>{t("95% CI")}</dt><dd>{t("{lower} to {upper}", { lower: t(formatMeasure(stats.ci[0])), upper: t(formatMeasure(stats.ci[1])) })}</dd></div> : null}
            {stats.p_adj !== null ? <div><dt>{t("Adjusted p-value")}</dt><dd>{formatPValue(stats.p_adj)}</dd></div> : null}
            {stats.correction ? <div><dt>{t("Correction")}</dt><dd>{t(stats.correction)}</dd></div> : null}
          </dl>
        </>
      ) : <p className="comparison-test">{t("This design has no separate observation-level comparison.")}</p>}
    </div>
  );
}

function FourPL({ fit, unit }: { fit: NonNullable<Stats["dose_fit"]>; unit: string | null }) {
  const { t } = useLanguage();
  const [lower, upper] = fit.ec50_ci ?? [];
  const hasInterval = lower !== undefined && upper !== undefined && lower < upper;

  return (
    <div className="analysis-detail">
      <h4 className="subheading">{t("Four-parameter logistic fit")}</h4>
      <dl className="summary-grid">
        <div><dt>EC50</dt><dd>{t(formatMeasure(fit.ec50))} {unit}</dd></div>
        <div><dt>{t("EC50 95% confidence interval")}</dt><dd>{hasInterval ? <>{t("{lower} to {upper}", { lower: formatMeasure(lower), upper: formatMeasure(upper) })} {unit}</> : t("Unavailable")}</dd></div>
        <div><dt>{t("Hill slope")}</dt><dd>{t(formatMeasure(fit.hill))}</dd></div>
        <div><dt>R²</dt><dd>{t(formatMeasure(fit.r2))}</dd></div>
        <div><dt>{t("Lower asymptote")}</dt><dd>{t(formatMeasure(fit.bottom))}</dd></div>
        <div><dt>{t("Upper asymptote")}</dt><dd>{t(formatMeasure(fit.top))}</dd></div>
      </dl>
    </div>
  );
}

export function Statistics({ stats, isDose }: { stats: Stats; isDose: boolean }) {
  const { t } = useLanguage();
  const notes = Object.entries(stats.notes).filter(([, value]) => value);
  const assumptions = Object.entries(stats.assumptions);
  const effects = Object.entries(stats.effects ?? {});
  const naiveP = stats.alt?.p ?? null;
  const modelP = stats.p;
  const threshold = 0.05;
  const crossesThreshold = !isDose
    && naiveP !== null && Number.isFinite(naiveP) && naiveP < threshold
    && modelP !== null && Number.isFinite(modelP) && modelP >= threshold;

  return (
    <>
      <div className="section-heading">
        <div>
          <h3>{t(isDose ? "Concentration–response" : "Statistical comparisons")}</h3>
          <p>{t(isDose ? "Review the fitted response and parameter estimates." : "The design-aware result uses the analysis units recorded in the design.")}</p>
        </div>
        {stats.self_tests?.total ? (
          <span className="count-tag">{t("{passed} of {total} self-tests passed", { passed: stats.self_tests.passed, total: stats.self_tests.total })}</span>
        ) : null}
      </div>
      <div className="comparison-grid">
        {!isDose || stats.alt ? <ComparisonCard heading="Naive p-value" stats={stats.alt} showProbability /> : null}
        <ComparisonCard heading={isDose ? "Dose model" : "Design-aware p-value"} stats={stats} primary showProbability={!isDose} />
      </div>
      {crossesThreshold ? (
        <div className="threshold-note">
          <h4>{t("Significance changes at p = {threshold}", { threshold })}</h4>
          <p>{t("Using the reported p-values at full precision, the naive result falls below {threshold}. The design-aware result reaches or exceeds {threshold}.", { threshold })}</p>
        </div>
      ) : null}
      {stats.dose_fit ? <FourPL fit={stats.dose_fit} unit={stats.dose_unit} /> : null}
      {assumptions.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">{t("Assumption checks")}</h4>
          <dl className="metric-list">
            {assumptions.map(([label, result]) => (
              <div key={label}>
                <dt>{t(displayLabel(label))}</dt>
                <dd className={result === true ? "check-pass" : result === false ? "check-review" : undefined}>
                  {t(typeof result === "boolean" ? result ? "Pass" : "Review" : formatMeasure(result))}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
      {effects.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">{t("Model effects")}</h4>
          <div className="comparison-grid">
            {effects.map(([effect, result]) => (
              <ComparisonCard stats={result} heading={displayLabel(effect)} key={effect} showProbability />
            ))}
          </div>
        </div>
      ) : null}
      {stats.comparisons.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">{t("Pairwise comparisons")}</h4>
          <div className="data-table-frame" tabIndex={0} aria-label={t("Scrollable pairwise comparisons")}>
            <table aria-label={t("Pairwise comparisons")}>
              <thead><tr><th scope="col">{t("Groups")}</th><th scope="col">{t("Test")}</th><th scope="col">p</th><th scope="col">{t("Adjusted p")}</th></tr></thead>
              <tbody>{stats.comparisons.map(comparison => (
                <tr key={JSON.stringify([comparison.a, comparison.b, comparison.test])}>
                  <th scope="row">{comparison.a} / {comparison.b}</th>
                  <td>{comparison.test ? t(comparison.test) : "—"}</td>
                  <td>{t(formatPValue(comparison.p))}</td>
                  <td>{t(formatPValue(comparison.p_adj))}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      ) : null}
      {notes.length ? (
        <>
          <h4 className="subheading">{t("Analysis notes")}</h4>
          <dl className="metric-list">
            {notes.map(([label, value]) => <div key={label}><dt>{t(displayLabel(label))}</dt><dd>{value}</dd></div>)}
          </dl>
        </>
      ) : null}
    </>
  );
}
