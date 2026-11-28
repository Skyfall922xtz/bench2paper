import { useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import {
  Activity, Archive, ArrowDownToLine, Check, ChevronDown, CircleAlert, ClipboardList, Copy,
  FileChartColumn, FileSpreadsheet, FlaskConical, GitFork, ScrollText, ShieldCheck, Table2,
} from "lucide-react";

import { artifactUrl, formatConfidence, formatCount, formatMeasure, tabs, templates } from "../model";
import type { Comparison, DatasetResult, JobSnapshot, Tab, Template } from "../model";

const tabIcons = {
  Data: Table2, Design: GitFork, Stats: Activity, Paper: ScrollText, Compliance: ShieldCheck, Bundle: Archive,
};

const sourceCopy = { live: "Live analysis", cache: "Cache replay", demo: "Demo replay" };

interface ResultProps {
  datasets: DatasetResult[];
  job: JobSnapshot | null;
  pending: boolean;
  onTemplate: (template: Template) => void;
}

export function Results({ datasets, job, pending, onTemplate }: ResultProps) {
  const [activeTab, setActiveTab] = useState<Tab>("Data");
  const [selectedFilename, setSelectedFilename] = useState<string>();
  const tabRefs = useRef<Partial<Record<Tab, HTMLButtonElement | null>>>({});
  const dataset = datasets.find(entry => entry.filename === selectedFilename) ?? datasets[0];
  const isExample = !job && !pending;

  function switchTab(event: KeyboardEvent<HTMLButtonElement>, tab: Tab) {
    let index = tabs.indexOf(tab);
    switch (event.key) {
      case "ArrowLeft": index = (index + tabs.length - 1) % tabs.length; break;
      case "ArrowRight": index = (index + 1) % tabs.length; break;
      case "Home": index = 0; break;
      case "End": index = tabs.length - 1; break;
      default: return;
    }
    const next = tabs[index];
    if (!next) return;
    event.preventDefault();
    setActiveTab(next);
    tabRefs.current[next]?.focus();
  }

  return (
    <section className="panel results-panel" aria-labelledby="results-heading" aria-busy={pending}>
      <div className="panel-heading">
        <span className="panel-icon"><FileChartColumn size={19} /></span>
        <div>
          <h2 id="results-heading">Analysis results</h2>
          <p>{job?.result ? `${formatCount(datasets.length)} ${datasets.length === 1 ? "dataset" : "datasets"} analyzed` : "Inspect the data, analysis, and exportable outputs."}</p>
        </div>
        {job?.result ? <span className="pill source-tag"><span className="pill-dot" />{sourceCopy[job.source]}</span> :
          isExample ? <span className="pill example-tag"><FlaskConical size={13} /> Example preview</span> : null}
      </div>

      {dataset ? (
        <>
          <div className="result-file-bar">
            <label htmlFor="result-dataset"><FileSpreadsheet size={16} /> Result dataset</label>
            <div className="select-wrap result-select">
              <select id="result-dataset" value={dataset.filename} onChange={event => setSelectedFilename(event.target.value)}>
                {datasets.map(entry => <option key={entry.filename} value={entry.filename}>{entry.filename}</option>)}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </div>

          <div role="tablist" aria-label="Result views" className="result-tabs">
            {tabs.map(tab => {
              const Icon = tabIcons[tab];
              return (
                <button
                  type="button"
                  role="tab"
                  key={tab}
                  id={`tab-${tab}`}
                  aria-controls={`panel-${tab}`}
                  aria-selected={tab === activeTab}
                  tabIndex={tab === activeTab ? 0 : -1}
                  ref={element => { tabRefs.current[tab] = element; }}
                  onKeyDown={event => switchTab(event, tab)}
                  onClick={() => setActiveTab(tab)}
                >
                  <Icon size={16} />
                  {tab}
                </button>
              );
            })}
          </div>

          {tabs.map(tab => (
            <div key={tab} role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0} hidden={tab !== activeTab} className="result-content">
              {tab === activeTab ? <ResultTab tab={tab} dataset={dataset} jobId={job?.job_id} onTemplate={onTemplate} /> : null}
            </div>
          ))}
        </>
      ) : (
        <div className="empty-results">
          <FileChartColumn size={28} strokeWidth={1.5} />
          <p>{pending ? "Analysis in progress" : "No results for this run"}</p>
          <span>{pending ? "Results appear here when the pipeline completes." : "Check the decision log or run the analysis again."}</span>
        </div>
      )}
    </section>
  );
}

function ResultTab({ tab, dataset, jobId, onTemplate }: {
  tab: Tab;
  dataset: DatasetResult;
  jobId: string | undefined;
  onTemplate: (template: Template) => void;
}) {
  switch (tab) {
    case "Data": return <Data dataset={dataset} />;
    case "Design": return <Design design={dataset.design} />;
    case "Stats": return <Statistics statistics={dataset.stats} />;
    case "Paper": return <Paper key={`${jobId}-${dataset.filename}`} dataset={dataset} jobId={jobId} onTemplate={onTemplate} />;
    case "Compliance": return <Compliance checks={dataset.report.compliance} />;
    case "Bundle": return <Bundle bundle={dataset.bundle} jobId={jobId} />;
  }
}

function Data({ dataset }: { dataset: DatasetResult }) {
  const { columns, preview, row_count: rowCount } = dataset;
  return (
    <>
      <div className="section-heading">
        <div>
          <h3>Data preview</h3>
          <p>Showing {formatCount(preview.length)} of {formatCount(rowCount)} rows.</p>
        </div>
        <span className="count-tag">{formatCount(columns.length)} columns</span>
      </div>
      <div className="data-table-frame" tabIndex={0} aria-label="Scrollable data preview">
        <table aria-label="Data preview">
          <thead>
            <tr>
              <th scope="col" className="row-index">Row</th>
              {columns.map(column => (
                <th scope="col" key={column.name}>
                  <span>{column.name}</span>
                  <small>{[column.role, column.unit, column.dtype].filter(Boolean).join(" · ")}</small>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {preview.map((row, index) => (
              <tr key={index}>
                <th scope="row" className="row-index">{index + 1}</th>
                {columns.map(column => <td key={column.name}>{String(row[column.name] ?? "—")}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="schema-details">
        <summary>Inferred column roles</summary>
        <ul>
          {columns.map(column => (
            <li key={column.name}>
              <span>{column.name}</span><span>{column.role}</span>
              <span>{column.confidence === null ? "—" : formatConfidence(column.confidence)}</span>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

function Design({ design }: { design: DatasetResult["design"] }) {
  const { replication, factors } = design;
  return (
    <>
      <div className="section-heading">
        <div><h3>Experimental design</h3><p>{design.summary}</p></div>
      </div>
      <dl className="summary-grid">
        <div><dt>Outcome</dt><dd>{design.outcome}</dd></div>
        <div><dt>Test family</dt><dd>{design.test_family}</dd></div>
        <div><dt>Independent units</dt><dd>{formatCount(replication.independent_n)} <small>· {replication.unit}</small></dd></div>
        <div><dt>Observations</dt><dd>{formatCount(replication.observations)} <small>· {replication.paired ? "paired" : "unpaired"}</small></dd></div>
      </dl>
      <h4 className="subheading">Factors and levels</h4>
      {Object.keys(factors).length ? (
        <dl className="factor-list">
          {Object.entries(factors).map(([factor, levels]) => (
            <div key={factor}>
              <dt>{factor}</dt>
              <dd>{levels.map((value, index) => <span className="count-tag" key={index}>{String(value ?? "—")}</span>)}</dd>
            </div>
          ))}
        </dl>
      ) : <p className="muted">No factors were inferred for this dataset.</p>}
    </>
  );
}

function ComparisonCard({ comparison, heading, primary }: {
  comparison: Comparison | null;
  heading: string;
  primary?: boolean;
}) {
  return (
    <div className={`comparison-card ${primary ? "comparison-primary" : ""}`}>
      <h4>{heading}</h4>
      {comparison ? (
        <>
          <p className="p-value"><span>p</span> {comparison.p_value === null ? "Unavailable" : `= ${Number(comparison.p_value.toPrecision(4))}`}</p>
          <p className="comparison-test">{comparison.test}</p>
          <dl className="comparison-details">
            <div><dt>Sample size</dt><dd>{formatCount(comparison.n)} · {comparison.unit}</dd></div>
            <div><dt>Statistic</dt><dd>{formatMeasure(comparison.statistic)}</dd></div>
            {comparison.df === null ? null : <div><dt>Degrees of freedom</dt><dd>{comparison.df}</dd></div>}
            {comparison.estimate === null ? null : <div><dt>Estimate</dt><dd>{formatMeasure(comparison.estimate)}</dd></div>}
            {comparison.ci === null ? null : <div><dt>95% CI</dt><dd>{comparison.ci.map(formatMeasure).join(" to ")}</dd></div>}
          </dl>
        </>
      ) : <p className="comparison-test">This design has no separate observation-level comparison.</p>}
    </div>
  );
}

function Statistics({ statistics }: { statistics: DatasetResult["stats"] }) {
  return (
    <>
      <div className="section-heading">
        <div><h3>Statistical comparisons</h3><p>Compare the observation-level test with the design-aware analysis.</p></div>
      </div>
      <div className="comparison-grid">
        <ComparisonCard heading="Naive p-value" comparison={statistics.alt} />
        <ComparisonCard heading="Design-aware p-value" comparison={statistics.primary} primary />
      </div>
      {statistics.notes.length ? (
        <>
          <h4 className="subheading">Analysis notes</h4>
          <ul className="notes-list">{statistics.notes.map((note, index) => <li key={index}>{note}</li>)}</ul>
        </>
      ) : null}
    </>
  );
}

function FigurePreview({ figure }: { figure: DatasetResult["figure"] }) {
  const { groups, means } = figure.spec;
  if (!Array.isArray(groups) || !Array.isArray(means)) return null;

  return (
    <figure className="mock-figure" aria-label="Example bar chart of control and treated groups">
      <div className="mock-chart-title">{figure.title}</div>
      <div className="mock-chart">
        <div className="mock-y-axis" aria-hidden="true"><span>1.0</span><span>0.5</span><span>0.0</span></div>
        <div className="mock-bars">
          {groups.map((group, index) => (
            <div className="mock-bar" key={String(group)} style={{ height: `${Number(means[index]) * 100}%` }}>
              <span>{String(group)}</span>
            </div>
          ))}
        </div>
      </div>
    </figure>
  );
}

function Paper({ dataset, jobId, onTemplate }: {
  dataset: DatasetResult;
  jobId: string | undefined;
  onTemplate: (template: Template) => void;
}) {
  const [figureError, setFigureError] = useState(false);
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const { figure, report } = dataset;
  const artifacts = Object.entries(figure.artifacts);
  const preview = figure.artifacts.png ?? figure.artifacts.svg;
  const paper = [
    ["Methods", report.methods],
    ["Results", report.results],
    ["Figure caption", report.caption],
  ] as const;

  async function copyPaper() {
    try {
      await navigator.clipboard.writeText(paper.map(([label, copy]) => `${label}\n${copy}`).join("\n\n"));
      setCopyStatus("Paper text copied.");
    } catch {
      setCopyStatus("Clipboard unavailable. You can select the text below.");
    }
  }

  return (
    <>
      <div className="section-heading figure-heading">
        <div><h3>Figure and paper</h3><p>{figure.title}</p></div>
        <label className="template-field">
          <span>Figure template</span>
          <div className="select-wrap">
            <select disabled={!jobId} value={figure.template} onChange={event => onTemplate(event.target.value as Template)}>
              {templates.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </div>
        </label>
      </div>
      {jobId ? (
        <div className="figure-frame">
          {preview && !figureError ? <img src={artifactUrl(jobId, preview)} alt={figure.title} onError={() => setFigureError(true)} /> :
            <div className="figure-unavailable"><CircleAlert size={20} /> The figure preview is unavailable. Export links are below.</div>}
        </div>
      ) : <FigurePreview figure={figure} />}

      {jobId && artifacts.length ? (
        <div className="format-links" aria-label="Figure downloads">
          {artifacts.map(([format, path]) => (
            <a className="button button-neutral" key={format} href={artifactUrl(jobId, path)} download>
              <ArrowDownToLine size={15} /> {format.toUpperCase()}
            </a>
          ))}
        </div>
      ) : null}

      <div className="paper-head">
        <h4>Draft text</h4>
        <button type="button" className="text-button" onClick={() => void copyPaper()}><Copy size={15} /> Copy paper text</button>
      </div>
      {copyStatus ? <p className="copy-status" role="status">{copyStatus}</p> : null}
      <dl className="paper-sections">
        {paper.map(([label, copy]) => <div key={label}><dt>{label}</dt><dd>{copy}</dd></div>)}
      </dl>
    </>
  );
}

function Compliance({ checks }: { checks: DatasetResult["report"]["compliance"] }) {
  const passed = checks.filter(check => check.passed).length;
  return (
    <>
      <div className="section-heading">
        <div><h3>Figure compliance</h3><p>Checks against the selected journal preset.</p></div>
        <span className="count-tag">{passed} of {checks.length} passed</span>
      </div>
      <ul className="compliance-list">
        {checks.map((check, index) => (
          <li key={index}>
            <span className={`check-icon ${check.passed ? "check-pass" : "check-review"}`}>
              {check.passed ? <Check size={17} /> : <CircleAlert size={17} />}
            </span>
            <div><h4>{check.rule}</h4><p>{check.detail}</p></div>
            <span className={`check-status ${check.passed ? "check-pass" : "check-review"}`}>{check.passed ? "Pass" : "Review"}</span>
          </li>
        ))}
      </ul>
    </>
  );
}

function Bundle({ bundle, jobId }: { bundle: DatasetResult["bundle"]; jobId: string | undefined }) {
  return (
    <>
      <div className="section-heading">
        <div><h3>Reproducibility bundle</h3><p>Download the archive and inspect the analysis manifest.</p></div>
      </div>
      <dl className="hash-block"><dt>Source SHA-256</dt><dd><code>{bundle.input_sha256}</code></dd></dl>
      {jobId ? (
        <div className="format-links">
          <a className="button button-primary" href={artifactUrl(jobId, bundle.archive)} download><Archive size={16} /> Reproducibility bundle</a>
          <a className="button button-neutral" href={artifactUrl(jobId, bundle.manifest)} download><ClipboardList size={16} /> Manifest</a>
        </div>
      ) : <p className="muted">Run an analysis to generate downloadable artifacts.</p>}
    </>
  );
}
