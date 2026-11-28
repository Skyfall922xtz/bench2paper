import { displayLabel, formatCount, formatMeasure, formatPValue } from "../model";
import type { Stats } from "../model";

function ComparisonCard({ stats, heading, primary, showProbability }: {
  stats: Stats | null;
  heading: string;
  primary?: boolean;
  showProbability: boolean;
}) {
  return (
    <div className={`comparison-card ${primary ? "comparison-primary" : ""}`}>
      <h4>{heading}</h4>
      {stats ? (
        <>
          {showProbability ? (
            <p className="p-value">{stats.p === null ? "p unavailable" : <><span>p</span> = {formatPValue(stats.p)}</>}</p>
          ) : null}
          <p className="comparison-test">{stats.test}</p>
          <dl className="comparison-details">
            <div><dt>Sample size</dt><dd>{formatCount(stats.n_used)}</dd></div>
            {stats.statistic !== null ? <div><dt>Statistic</dt><dd>{formatMeasure(stats.statistic)}</dd></div> : null}
            {stats.df.length ? <div><dt>Degrees of freedom</dt><dd>{stats.df.map(formatMeasure).join(", ")}</dd></div> : null}
            {stats.effect_name && stats.effect_size !== null ? (
              <div><dt>{stats.effect_name}</dt><dd>{formatMeasure(stats.effect_size)}</dd></div>
            ) : null}
            {stats.ci ? <div><dt>95% CI</dt><dd>{stats.ci.map(formatMeasure).join(" to ")}</dd></div> : null}
            {stats.p_adj !== null ? <div><dt>Adjusted p-value</dt><dd>{formatPValue(stats.p_adj)}</dd></div> : null}
            {stats.correction ? <div><dt>Correction</dt><dd>{stats.correction}</dd></div> : null}
          </dl>
        </>
      ) : <p className="comparison-test">This design has no separate observation-level comparison.</p>}
    </div>
  );
}

function FourPL({ fit, unit }: { fit: NonNullable<Stats["dose_fit"]>; unit: string | null }) {
  const [lower, upper] = fit.ec50_ci ?? [];
  const hasInterval = lower !== undefined && upper !== undefined && lower < upper;

  return (
    <div className="analysis-detail">
      <h4 className="subheading">Four-parameter logistic fit</h4>
      <dl className="summary-grid">
        <div><dt>EC50</dt><dd>{formatMeasure(fit.ec50)} {unit}</dd></div>
        <div><dt>EC50 95% confidence interval</dt><dd>{hasInterval ? `${formatMeasure(lower)} to ${formatMeasure(upper)} ${unit ?? ""}` : "Unavailable"}</dd></div>
        <div><dt>Hill slope</dt><dd>{formatMeasure(fit.hill)}</dd></div>
        <div><dt>R²</dt><dd>{formatMeasure(fit.r2)}</dd></div>
        <div><dt>Lower asymptote</dt><dd>{formatMeasure(fit.bottom)}</dd></div>
        <div><dt>Upper asymptote</dt><dd>{formatMeasure(fit.top)}</dd></div>
      </dl>
    </div>
  );
}

export function Statistics({ stats, isDose }: { stats: Stats; isDose: boolean }) {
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
          <h3>{isDose ? "Concentration–response" : "Statistical comparisons"}</h3>
          <p>{isDose ? "Review the fitted response and parameter estimates." : "The design-aware result uses the analysis units recorded in the design."}</p>
        </div>
        {stats.self_tests?.total ? (
          <span className="count-tag">{stats.self_tests.passed} of {stats.self_tests.total} self-tests passed</span>
        ) : null}
      </div>
      <div className="comparison-grid">
        {!isDose || stats.alt ? <ComparisonCard heading="Naive p-value" stats={stats.alt} showProbability /> : null}
        <ComparisonCard heading={isDose ? "Dose model" : "Design-aware p-value"} stats={stats} primary showProbability={!isDose} />
      </div>
      {crossesThreshold ? (
        <div className="threshold-note">
          <h4>Significance changes at p = {threshold}</h4>
          <p>Using the reported p-values at full precision, the naive result falls below {threshold}. The design-aware result reaches or exceeds {threshold}.</p>
        </div>
      ) : null}
      {stats.dose_fit ? <FourPL fit={stats.dose_fit} unit={stats.dose_unit} /> : null}
      {assumptions.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">Assumption checks</h4>
          <dl className="metric-list">
            {assumptions.map(([label, result]) => (
              <div key={label}>
                <dt>{displayLabel(label)}</dt>
                <dd className={result === true ? "check-pass" : result === false ? "check-review" : undefined}>
                  {typeof result === "boolean" ? result ? "Pass" : "Review" : formatMeasure(result)}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
      {effects.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">Model effects</h4>
          <div className="comparison-grid">
            {effects.map(([effect, result]) => (
              <ComparisonCard stats={result} heading={displayLabel(effect)} key={effect} showProbability />
            ))}
          </div>
        </div>
      ) : null}
      {stats.comparisons.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">Pairwise comparisons</h4>
          <div className="data-table-frame" tabIndex={0} aria-label="Scrollable pairwise comparisons">
            <table aria-label="Pairwise comparisons">
              <thead><tr><th scope="col">Groups</th><th scope="col">Test</th><th scope="col">p</th><th scope="col">Adjusted p</th></tr></thead>
              <tbody>{stats.comparisons.map(comparison => (
                <tr key={JSON.stringify([comparison.a, comparison.b, comparison.test])}>
                  <th scope="row">{comparison.a} / {comparison.b}</th>
                  <td>{comparison.test || "—"}</td>
                  <td>{formatPValue(comparison.p)}</td>
                  <td>{formatPValue(comparison.p_adj)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </div>
      ) : null}
      {notes.length ? (
        <>
          <h4 className="subheading">Analysis notes</h4>
          <dl className="metric-list">
            {notes.map(([label, value]) => <div key={label}><dt>{displayLabel(label)}</dt><dd>{value}</dd></div>)}
          </dl>
        </>
      ) : null}
    </>
  );
}
