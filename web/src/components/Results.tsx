import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import {
  Activity, Archive, ArrowDownToLine, Check, ChevronDown, CircleAlert, ClipboardList, Copy,
  FileChartColumn, FileSpreadsheet, GitFork, ScrollText, ShieldCheck, Table2,
} from "lucide-react";

import { useLanguage } from "../language";
import type { Translate } from "../language";
import { artifactUrl, displayLabel, formatConfidence, formatCount, formatMeasure, tabs, templates, testFamilyLabels } from "../model";
import type { AdapterValidation, BundleResult, ComplianceCheck, DatasetResult, Figure, JobSnapshot, Tab, Template } from "../model";
import { Statistics } from "./Statistics";

const tabIcons = {
  Data: Table2, Design: GitFork, Stats: Activity, Paper: ScrollText, Compliance: ShieldCheck, Bundle: Archive,
};

const sourceCopy = { live: "Live analysis", cache: "Cache replay", demo: "Demo replay" };
const chartTitles: Record<Figure["kind"], string> = {
  line: "Time course", box: "Group distributions", violin: "Group distributions",
  paired: "Matched samples", heatmap: "Plate heatmap", "4pl": "Concentration–response",
};

function figureTitle(figure: Figure, index: number, t: Translate) {
  const title = typeof figure.spec.title === "string" && figure.spec.title.trim();
  return title || t("Figure {number} · {kind}", { number: index + 1, kind: t(chartTitles[figure.kind]) });
}

interface ResultProps {
  datasets: DatasetResult[];
  job: JobSnapshot | null;
  pending: boolean;
  onTemplate: (template: Template) => void;
  selectedFilename: string | undefined;
  onDatasetChange: (filename: string) => void;
  activeTab: Tab;
  onTabChange: (tab: Tab) => void;
}

export function Results({ datasets, job, pending, onTemplate, selectedFilename, onDatasetChange, activeTab, onTabChange }: ResultProps) {
  const { t } = useLanguage();
  const [figureSelection, setFigureSelection] = useState<Record<string, string>>({});
  const tabRefs = useRef<Partial<Record<Tab, HTMLButtonElement | null>>>({});
  const dataset = datasets.find(entry => entry.filename === selectedFilename) ?? datasets[0];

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
    onTabChange(next);
    tabRefs.current[next]?.focus();
  }

  return (
    <section id="results" className="panel results-panel" aria-labelledby="results-heading" aria-busy={pending}>
      <div className="panel-heading">
        <span className="panel-icon"><FileChartColumn size={19} /></span>
        <div>
          <h2 id="results-heading">{t("Analysis results")}</h2>
          {job?.result ? <p>{t(datasets.length === 1 ? "{count} dataset" : "{count} datasets", { count: formatCount(datasets.length) })}</p> : null}
        </div>
        {job?.result ? <span className="pill source-tag"><span className="pill-dot" />{t(sourceCopy[job.source])}</span> : null}
      </div>

      {dataset ? (
        <>
          <div className="result-file-bar">
            <label htmlFor="result-dataset"><FileSpreadsheet size={16} /> {t("Result dataset")}</label>
            <div className="select-wrap result-select">
              <select id="result-dataset" value={dataset.filename} onChange={event => onDatasetChange(event.target.value)}>
                {datasets.map(entry => <option key={entry.filename} value={entry.filename}>{entry.filename}</option>)}
              </select>
              <ChevronDown size={15} aria-hidden="true" />
            </div>
          </div>

          <div role="tablist" aria-label={t("Result views")} className="result-tabs">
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
                  onClick={() => onTabChange(tab)}
                >
                  <Icon size={16} />
                  {t(tab)}
                </button>
              );
            })}
          </div>

          {tabs.map(tab => (
            <div key={tab} role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0} hidden={tab !== activeTab} className="result-content">
              {tab === activeTab && job ? (
                <ResultTab
                  tab={tab}
                  dataset={dataset}
                  jobId={job.job_id}
                  selectedFigure={figureSelection[dataset.filename]}
                  onFigure={figureId => setFigureSelection(current => ({ ...current, [dataset.filename]: figureId }))}
                  onTemplate={onTemplate}
                />
              ) : null}
            </div>
          ))}
        </>
      ) : (
        <div className="empty-results">
          <p>{t(pending ? "Analysis in progress" : job ? "No results for this run" : "No analysis yet")}</p>
          {!pending && job ? <a href="#decisions">{t("Open the decision log")}</a> : null}
        </div>
      )}
    </section>
  );
}

function ResultTab({ tab, dataset, jobId, selectedFigure, onFigure, onTemplate }: {
  tab: Tab;
  dataset: DatasetResult;
  jobId: string;
  selectedFigure: string | undefined;
  onFigure: (id: string) => void;
  onTemplate: (template: Template) => void;
}) {
  switch (tab) {
    case "Data": return <Data dataset={dataset} />;
    case "Design": return <Design design={dataset.design} rowCount={dataset.row_count} />;
    case "Stats": return <Statistics stats={dataset.stats} isDose={dataset.design.test_family === "4pl"} />;
    case "Paper": {
      const figures = dataset.figures?.length ? dataset.figures : [dataset.figure];
      const index = Math.max(0, figures.findIndex(figure => figure.id === selectedFigure));
      const figure = figures[index] ?? dataset.figure;
      return (
        <Paper
          key={`${jobId}-${figure.id}`}
          figures={figures}
          figure={figure}
          index={index}
          report={dataset.report}
          jobId={jobId}
          onFigure={onFigure}
          onTemplate={onTemplate}
        />
      );
    }
    case "Compliance": return <Compliance checks={dataset.report.compliance} qc={dataset.stats.qc} />;
    case "Bundle": return <Bundle key={`${jobId}-${dataset.filename}`} bundle={dataset.bundle} jobId={jobId} />;
  }
}

function Data({ dataset }: { dataset: DatasetResult }) {
  const { t } = useLanguage();
  const { columns, preview, row_count: rowCount, ingest } = dataset;
  const metadata = Object.entries(ingest?.raw_metadata ?? {});
  return (
    <>
      <div className="section-heading">
        <div>
          <h3>{t("Data preview")}</h3>
          <p>{t("Showing {shown} of {total} rows.", { shown: formatCount(preview.length), total: formatCount(rowCount) })}</p>
        </div>
        <span className="count-tag">{t("{count} columns", { count: formatCount(columns.length) })}</span>
      </div>
      <div className="data-table-frame" tabIndex={0} aria-label={t("Scrollable data preview")}>
        <table aria-label={t("Data preview")}>
          <thead>
            <tr>
              <th scope="col" className="row-index">{t("Row")}</th>
              {columns.map(column => (
                <th scope="col" key={column.name}>
                  <span>{column.name}</span>
                  <small>{[t(column.role), column.unit, t(column.dtype)].filter(Boolean).join(" · ")}</small>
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
        <summary>{t("Inferred column roles")}</summary>
        <ul>
          {columns.map(column => (
            <li key={column.name}>
              <span>{column.name}</span><span>{t(column.role)}</span>
              <span>{column.confidence === null ? "—" : formatConfidence(column.confidence)}</span>
            </li>
          ))}
        </ul>
      </details>
      {ingest ? (
        <details className="schema-details">
          <summary>{t("Source and instrument metadata")}</summary>
          <dl className="metric-list">
            <div><dt>{t("Container")}</dt><dd>{ingest.container}</dd></div>
            <div><dt>{t("Adapter")}</dt><dd>{ingest.adapter_id}</dd></div>
            {metadata.map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{value}</dd></div>)}
          </dl>
        </details>
      ) : null}
      <HeldOutValidation receipt={ingest?.adapter_validation} />
    </>
  );
}

const proposalSources = new Map([
  ["llm", "Language model"],
  ["structural", "Structural inference"],
  ["cache", "Cached proposal"],
]);

function HeldOutValidation({ receipt }: { receipt?: AdapterValidation | null }) {
  const { t } = useLanguage();
  const passed = receipt?.checks.filter(check => check.passed).length ?? 0;

  return (
    <section className="analysis-detail" aria-labelledby="adapter-validation-heading">
      <div className="section-heading">
        <div>
          <h3 id="adapter-validation-heading">{t("Held-out adapter validation")}</h3>
          {!receipt ? <p>{t("No held-out validation receipt is available for this dataset.")}</p> : null}
        </div>
        {receipt?.checks.length ? (
          <span className={`count-tag ${passed === receipt.checks.length ? "check-pass" : "check-review"}`}>
            {t("{passed} of {total} checks passed", { passed, total: receipt.checks.length })}
          </span>
        ) : null}
      </div>

      {receipt ? (
        <>
          <dl className="metric-list validation-metadata">
            <div><dt>{t("Validated adapter")}</dt><dd><code>{receipt.adapter_id}</code></dd></div>
            <div><dt>{t("Proposal source")}</dt><dd>{t(proposalSources.get(receipt.proposal_source) ?? receipt.proposal_source)}</dd></div>
            <div><dt>{t("Validation confidence")}</dt><dd>{formatConfidence(receipt.confidence)}</dd></div>
          </dl>
          {receipt.checks.length ? <CheckList checks={receipt.checks} /> : <p className="muted">{t("No individual checks were recorded.")}</p>}
          <details className="schema-details">
            <summary>{t("Validated adapter YAML")}</summary>
            <pre className="adapter-yaml" tabIndex={0} aria-label={t("Adapter YAML code")}><code>{receipt.yaml}</code></pre>
          </details>
        </>
      ) : null}
    </section>
  );
}

function Design({ design, rowCount }: { design: DatasetResult["design"]; rowCount: number }) {
  const { t } = useLanguage();
  const { replication, factors } = design;
  return (
    <>
      <div className="section-heading">
        <div><h3>{t("Experimental design")}</h3>{replication.nesting ? <p>{replication.nesting}</p> : null}</div>
      </div>
      <dl className="summary-grid">
        <div><dt>{t("Outcome")}</dt><dd>{design.response} {design.response_unit ? <small>· {design.response_unit}</small> : null}</dd></div>
        <div><dt>{t("Test family")}</dt><dd>{t(testFamilyLabels[design.test_family])}</dd></div>
        <div><dt>{t("Biological replicates")}</dt><dd>{replication.level === "unknown" ? t("Unresolved") : formatCount(replication.n_bio)}</dd></div>
        <div><dt>{t("Observations")}</dt><dd>{formatCount(rowCount)} <small>· {t(design.pairing ? "paired" : "unpaired")}</small></dd></div>
        {design.subject_col ? <div><dt>{t("Subject identifier")}</dt><dd>{design.subject_col}</dd></div> : null}
        {replication.technical_col ? <div><dt>{t("Technical replicate column")}</dt><dd>{replication.technical_col}</dd></div> : null}
        {design.blocking ? <div><dt>{t("Blocking factor")}</dt><dd>{design.blocking}</dd></div> : null}
        {design.time_col ? <div><dt>{t("Time column")}</dt><dd>{design.time_col}</dd></div> : null}
        {design.dose_col ? <div><dt>{t("Dose column")}</dt><dd>{design.dose_col}</dd></div> : null}
      </dl>
      <h4 className="subheading">{t("Factors and levels")}</h4>
      {Object.keys(factors).length ? (
        <dl className="factor-list">
          {Object.entries(factors).map(([factor, levels]) => (
            <div key={factor}>
              <dt>{factor}</dt>
              <dd>{levels.map((value, index) => <span className="count-tag" key={index}>{value}</span>)}</dd>
            </div>
          ))}
        </dl>
      ) : <p className="muted">{t("No factors were inferred for this dataset.")}</p>}
    </>
  );
}

function Paper({ figures, figure, index, report, jobId, onFigure, onTemplate }: {
  figures: Figure[];
  figure: Figure;
  index: number;
  report: DatasetResult["report"];
  jobId: string;
  onFigure: (id: string) => void;
  onTemplate: (template: Template) => void;
}) {
  const { t } = useLanguage();
  const [figureError, setFigureError] = useState(false);
  const [copyStatus, setCopyStatus] = useState<string | null>(null);
  const title = figureTitle(figure, index, t);
  const artifacts = Object.entries(figure.files);
  const preview = figure.files.png ?? figure.files.svg;
  const currentCaption = figure.caption || report.captions[index];
  const paper: [string, string][] = [
    ["Methods", report.methods],
    ["Results", report.results],
  ];
  if (currentCaption) paper.push(["Figure caption", currentCaption]);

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
        <div>
          <h3>{t("Figure and paper")}</h3>
          <p>{title} · {formatMeasure(figure.width_mm)} mm · {formatCount(figure.dpi)} dpi</p>
        </div>
        <label className="template-field">
          <span>{t("Figure template")}</span>
          <div className="select-wrap">
            <select value={figure.template} onChange={event => onTemplate(event.target.value as Template)}>
              {templates.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </div>
        </label>
      </div>
      {figures.length > 1 ? (
        <div className="result-file-bar">
          <label htmlFor="result-figure"><FileChartColumn size={16} /> {t("Result figure")}</label>
          <div className="select-wrap result-select">
            <select id="result-figure" value={figure.id} onChange={event => onFigure(event.target.value)}>
              {figures.map((item, ordinal) => <option key={item.id} value={item.id}>{figureTitle(item, ordinal, t)}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </div>
        </div>
      ) : null}
      <div className="figure-frame">
        {preview && !figureError ? <img src={artifactUrl(jobId, preview)} alt={title} onError={() => setFigureError(true)} /> :
          <div className="figure-unavailable"><CircleAlert size={20} /> {t("The figure preview is unavailable.")}</div>}
      </div>

      {artifacts.length ? (
        <div className="format-links" role="group" aria-label={t("Figure downloads")}>
          {artifacts.map(([format, path]) => (
            <a className="button button-neutral" key={format} href={artifactUrl(jobId, path)} download={path.split("/").at(-1)}>
              <ArrowDownToLine size={15} /> {format.toUpperCase()}
            </a>
          ))}
        </div>
      ) : null}

      <div className="paper-head">
        <h4>{t("Draft text")}</h4>
        <button type="button" className="text-button" onClick={() => void copyPaper()}><Copy size={15} /> {t("Copy paper text")}</button>
      </div>
      {copyStatus ? <p className="copy-status" role="status">{t(copyStatus)}</p> : null}
      <dl className="paper-sections">
        {paper.map(([label, copy]) => <div key={label}><dt>{t(label)}</dt><dd>{copy}</dd></div>)}
      </dl>
    </>
  );
}

function CheckList({ checks }: { checks: ComplianceCheck[] }) {
  const { t } = useLanguage();
  return (
    <ul className="compliance-list">
      {checks.map((check, index) => (
        <li key={index}>
          <span className={`check-icon ${check.passed ? "check-pass" : "check-review"}`}>
            {check.passed ? <Check size={17} /> : <CircleAlert size={17} />}
          </span>
          <div><h4>{check.rule}</h4><p>{check.detail}</p></div>
          <span className={`check-status ${check.passed ? "check-pass" : "check-review"}`}>{t(check.passed ? "Pass" : "Review")}</span>
        </li>
      ))}
    </ul>
  );
}

function Compliance({ checks, qc }: {
  checks: DatasetResult["report"]["compliance"];
  qc: DatasetResult["stats"]["qc"];
}) {
  const { t } = useLanguage();
  const passed = checks.filter(check => check.passed).length;
  const metrics = Object.entries(qc ?? {});
  return (
    <>
      <div className="section-heading">
        <div><h3>{t("Figure compliance")}</h3><p>{t("Checks against the selected journal preset.")}</p></div>
        <span className="count-tag">{t("{passed} of {total} passed", { passed, total: checks.length })}</span>
      </div>
      <CheckList checks={checks} />
      {metrics.length ? (
        <div className="analysis-detail">
          <h4 className="subheading">{t("Data quality metrics")}</h4>
          <dl className="metric-list">
            {metrics.map(([key, value]) => <div key={key}><dt>{t(displayLabel(key))}</dt><dd>{t(formatMeasure(value))}</dd></div>)}
          </dl>
        </div>
      ) : null}
    </>
  );
}

function Bundle({ bundle, jobId }: { bundle: BundleResult; jobId: string }) {
  const { t } = useLanguage();
  const [inlineManifest, setInlineManifest] = useState<string>();
  useEffect(() => {
    if (bundle.manifest_path) return;
    const url = URL.createObjectURL(new Blob(
      [JSON.stringify(bundle.manifest, null, 2) + "\n"],
      { type: "application/json" },
    ));
    setInlineManifest(url);
    return () => URL.revokeObjectURL(url);
  }, [bundle.manifest, bundle.manifest_path]);

  const manifestUrl = bundle.manifest_path ? artifactUrl(jobId, bundle.manifest_path) : inlineManifest;
  const files = [bundle.reproduce_py, bundle.requirements].map(path => path.split(/[\\/]/).at(-1)).filter(Boolean);

  return (
    <>
      <div className="section-heading">
        <div><h3>{t("Reproducibility bundle")}</h3><p>{t("Download the archive and inspect the analysis manifest.")}</p></div>
      </div>
      {Object.keys(bundle.input_hashes).length ? (
        <dl className="hash-block">
          {Object.entries(bundle.input_hashes).map(([file, hash]) => (
            <div key={file}><dt>{t("Source SHA-256")} · {file}</dt><dd><code>{hash}</code></dd></div>
          ))}
        </dl>
      ) : null}
      {Object.keys(bundle.figure_hashes).length ? (
        <details className="schema-details">
          <summary>{t("Rendered figure checksums")}</summary>
          <dl className="hash-block">
            {Object.entries(bundle.figure_hashes).map(([figure, hash]) => (
              <div key={figure}><dt>{figure}</dt><dd><code>{hash}</code></dd></div>
            ))}
          </dl>
        </details>
      ) : null}
      {files.length ? <p className="muted">{t("Archive includes {files}.", { files: files.join(t(" and ")) })}</p> : null}
      <div className="format-links">
        <a className="button button-primary" href={artifactUrl(jobId, bundle.archive)} download={bundle.archive.split("/").at(-1)}><Archive size={16} /> {t("Reproducibility bundle")}</a>
        {manifestUrl ? (
          <a className="button button-neutral" href={manifestUrl} download="manifest.json"><ClipboardList size={16} /> {t("Manifest")}</a>
        ) : null}
      </div>
    </>
  );
}
