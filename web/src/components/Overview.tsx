import { Activity, ArrowUpRight, CheckCircle2, Database, FileStack, Images, ShieldCheck } from "lucide-react";

import { formatCount, latestStageEvents, stages, testFamilyLabels } from "../model";
import type { DatasetResult, JobSnapshot, Tab } from "../model";

export function Overview({ files, job, datasets, onTabChange }: {
  files: number;
  job: JobSnapshot | null;
  datasets: DatasetResult[];
  onTabChange: (tab: Tab) => void;
}) {
  const latest = latestStageEvents(job?.events ?? []);
  const complete = stages.filter(({ id }) => latest.get(id)?.status === "complete").length;
  const rows = datasets.reduce((total, dataset) => total + dataset.row_count, 0);
  const figures = datasets.reduce((total, dataset) => total + (dataset.figures?.length || 1), 0);
  const checks = datasets.flatMap(dataset => dataset.report.compliance);
  const passed = checks.filter(check => check.passed).length;
  const metrics = [
    { label: "Source files", value: formatCount(files), detail: "In the upload queue", href: "#sources", icon: FileStack, tone: "mint" },
    { label: "Pipeline progress", value: `${complete} / ${stages.length}`, detail: "Stages complete", href: "#pipeline", icon: Activity, tone: "blue" },
    { label: "Observations", value: job?.result ? formatCount(rows) : "—", detail: datasets.length ? `Across ${formatCount(datasets.length)} ${datasets.length === 1 ? "dataset" : "datasets"}` : "Available after analysis", href: "#results", tab: "Data" as const, icon: Database, tone: "violet" },
    { label: "Figure checks", value: checks.length ? `${passed} / ${checks.length}` : "—", detail: figures ? `${formatCount(figures)} figures generated` : "Available after analysis", href: "#results", tab: "Compliance" as const, icon: ShieldCheck, tone: "amber" },
  ];

  return (
    <section className="overview-grid" aria-label="Run overview">
      {metrics.map(({ label, value, detail, href, tab, icon: Icon, tone }) => (
        <a className={`overview-card tone-${tone}`} href={href} key={label} onClick={tab ? () => onTabChange(tab) : undefined}>
          <span className="overview-card-top"><span className="metric-icon"><Icon size={17} aria-hidden="true" /></span><ArrowUpRight size={15} aria-hidden="true" /></span>
          <span className="overview-label">{label}</span>
          <strong>{value}</strong>
          <span className="overview-detail">{detail}</span>
        </a>
      ))}
    </section>
  );
}

export function DatasetShortcuts({ datasets, onSelect }: {
  datasets: DatasetResult[];
  onSelect: (filename: string) => void;
}) {
  if (!datasets.length) return null;

  return (
    <section className="dataset-overview" aria-labelledby="dataset-overview-title">
      <h2 id="dataset-overview-title">Datasets in this run</h2>
      <div className="dataset-shortcuts">
        {datasets.map(dataset => {
          const figures = dataset.figures?.length || 1;
          return (
            <a href="#results" className="dataset-shortcut" key={dataset.filename} onClick={() => onSelect(dataset.filename)}>
              <span className="metric-icon"><Database size={17} aria-hidden="true" /></span>
              <div>
                <strong title={dataset.filename}>{dataset.filename}</strong>
                <span>{testFamilyLabels[dataset.design.test_family]}</span>
              </div>
              <ArrowUpRight size={15} className="dataset-arrow" aria-hidden="true" />
              <div className="dataset-meta">
                <span><CheckCircle2 size={13} aria-hidden="true" />{formatCount(dataset.row_count)} rows</span>
                <span><Images size={13} aria-hidden="true" />{formatCount(figures)} {figures === 1 ? "figure" : "figures"}</span>
              </div>
            </a>
          );
        })}
      </div>
    </section>
  );
}
