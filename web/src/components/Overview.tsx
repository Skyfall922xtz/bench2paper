import { ArrowRight } from "lucide-react";

import { useLanguage } from "../language";
import { formatCount, latestStageEvents, stages, testFamilyLabels } from "../model";
import type { DatasetResult, JobSnapshot, Tab } from "../model";

export function Overview({ files, job, datasets, onTabChange }: {
  files: number;
  job: JobSnapshot | null;
  datasets: DatasetResult[];
  onTabChange: (tab: Tab) => void;
}) {
  const { t } = useLanguage();
  const latest = latestStageEvents(job?.events ?? []);
  const complete = stages.filter(({ id }) => latest.get(id)?.status === "complete").length;
  const rows = datasets.reduce((total, dataset) => total + dataset.row_count, 0);
  const checks = datasets.flatMap(dataset => dataset.report.compliance);
  const passed = checks.filter(check => check.passed).length;

  return (
    <section className="run-summary" aria-label={t("Run overview")}>
      <dl className="run-metrics">
        <div><dt>{t("Files queued")}</dt><dd>{formatCount(files)}</dd></div>
        <div><dt>{t("Pipeline stages")}</dt><dd>{complete} / {stages.length}</dd></div>
        <div>
          <dt>{t("Observations")}</dt>
          <dd>{job?.result ? formatCount(rows) : "—"}</dd>
        </div>
        <div>
          <dt>{checks.length ? <a href="#results" onClick={() => onTabChange("Compliance")}>{t("Figure checks")}</a> : t("Figure checks")}</dt>
          <dd>{checks.length ? `${passed} / ${checks.length}` : "—"}</dd>
        </div>
      </dl>
    </section>
  );
}

export function DatasetShortcuts({ datasets, onSelect }: {
  datasets: DatasetResult[];
  onSelect: (filename: string) => void;
}) {
  const { t } = useLanguage();
  if (!datasets.length) return null;

  return (
    <section className="panel dataset-overview" aria-labelledby="dataset-overview-title">
      <h2 id="dataset-overview-title">{t("Datasets")}</h2>
      <ul className="dataset-register">
        {datasets.map(dataset => {
          const figures = dataset.figures?.length || 1;
          return (
            <li key={dataset.filename}>
              <a href="#results" className="dataset-shortcut" onClick={() => onSelect(dataset.filename)}>
                <strong>{dataset.filename}</strong>
                <span className="dataset-method">{t(testFamilyLabels[dataset.design.test_family])}</span>
                <span className="dataset-meta">{t("{count} rows", { count: formatCount(dataset.row_count) })}</span>
                <span className="dataset-meta">{t(figures === 1 ? "{count} figure" : "{count} figures", { count: formatCount(figures) })}</span>
                <ArrowRight size={15} className="dataset-arrow" aria-hidden="true" />
              </a>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
