import { useState } from "react";
import { Activity, Check, CircleAlert, Clock3, ListFilter, LoaderCircle, Search } from "lucide-react";

import { useLanguage } from "../language";
import { formatConfidence, formatMeasure, latestStageEvents, stages } from "../model";
import type { JobSnapshot, StageStatus } from "../model";

interface PipelineProps {
  job: JobSnapshot | null;
  pending: boolean;
  reconnecting: boolean;
}

export function Pipeline({ job, pending, reconnecting }: PipelineProps) {
  const { t } = useLanguage();
  const latest = latestStageEvents(job?.events ?? []);
  const completed = stages.filter(({ id }) => latest.get(id)?.status === "complete").length;
  const jobState = job?.status === "complete" ? "Complete" :
    job?.issue ? "Needs clarification" :
    job?.status === "failed" ? "Stopped" :
    reconnecting ? "Reconnecting" :
    pending ? "In progress" : "Ready";

  return (
    <aside id="pipeline" className="panel pipeline-panel" aria-labelledby="pipeline-heading">
      <div className="panel-heading">
        <span className="panel-icon"><Activity size={19} /></span>
        <div>
          <h2 id="pipeline-heading">{t("Pipeline")}</h2>
          <p>{t("{done} of {total} stages complete", { done: completed, total: stages.length })}</p>
        </div>
        <span className={`pill pill-${job?.status ?? "idle"}`} role="status">
          <span className="pill-dot" />{t(jobState)}
        </span>
      </div>

      <div className="progress-track" role="progressbar" aria-label={t("Pipeline stages complete")} aria-valuemin={0} aria-valuemax={stages.length} aria-valuenow={completed}>
        <span style={{ width: `${completed / stages.length * 100}%` }} />
      </div>

      <ol className="stage-list">
        {stages.map(({ id, label }, index) => {
          const status: StageStatus = latest.get(id)?.status ?? "pending";
          const duration = job?.result?.stage_timings_ms[id];
          return (
            <li key={id} className={`stage-${status}`}>
              <span className="stage-number" aria-hidden="true">
                {status === "complete" ? <Check size={15} strokeWidth={2.5} /> :
                  status === "running" ? <LoaderCircle size={15} className="spinner" /> :
                  status === "failed" ? <CircleAlert size={15} /> :
                  String(index + 1).padStart(2, "0")}
              </span>
              <span>{t(label)}</span>
              <span className={duration === undefined ? "stage-status" : "stage-status stage-duration"}>{duration !== undefined ? `${formatMeasure(duration)} ms` : t(status)}</span>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}

export function DecisionLog({ job }: Pick<PipelineProps, "job">) {
  const { t } = useLanguage();
  const [query, setQuery] = useState("");
  const [stage, setStage] = useState("");
  const entries = job?.result?.decisions ?? job?.events ?? [];
  const search = query.trim().toLowerCase();
  const stageOptions = [...new Set(entries.map(entry => entry.stage))];
  const selectedStage = stageOptions.includes(stage) ? stage : "";
  const stageLabel = (id: string) => stages.find(item => item.id === id)?.label ?? id;
  const visibleEntries = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) => {
    const text = "what" in entry ? `${entry.what} ${entry.why} ${entry.alternatives.join(" ")}` : entry.msg;
    const label = stageLabel(entry.stage);
    return (!selectedStage || entry.stage === selectedStage) &&
      (!search || [text, label, t(label)].some(value => value.toLowerCase().includes(search)));
  });
  return (
    <section id="decisions" className="panel decision-panel" aria-labelledby="decision-heading">
      <div className="panel-heading">
        <span className="panel-icon"><ListFilter size={19} /></span>
        <div>
          <h2 id="decision-heading">{t("Decision log")}</h2>
        </div>
        <span className="count-tag">{visibleEntries.length === entries.length ? t("{count} entries", { count: entries.length }) : t("{shown} of {total}", { shown: visibleEntries.length, total: entries.length })}</span>
      </div>

      {entries.length ? (
        <div className="log-filters">
          <label className="log-search"><Search size={15} aria-hidden="true" /><input aria-label={t("Search decisions")} type="search" placeholder={t("Search decisions")} value={query} onChange={event => setQuery(event.target.value)} /></label>
          <select aria-label={t("Filter decisions by stage")} value={selectedStage} onChange={event => setStage(event.target.value)}>
            <option value="">{t("All stages")}</option>
            {stageOptions.map(name => <option key={name} value={name}>{t(stageLabel(name))}</option>)}
          </select>
        </div>
      ) : null}
      {visibleEntries.length ? (
        <ol className="decisions" aria-label={t("Analysis decisions")}>
          {visibleEntries.map(({ entry, index }) => (
            <li key={index}>
              <span className="decisions-stage">{t(stageLabel(entry.stage))}</span>
              <div className="decision-content">
                {"what" in entry ? (
                  <>
                    <strong>{entry.what}</strong>
                    {entry.why ? <p>{entry.why}</p> : null}
                    {entry.alternatives.length ? (
                      <details><summary>{t("Alternatives")}</summary><ul>{entry.alternatives.map(option => <li key={option}>{option}</li>)}</ul></details>
                    ) : null}
                  </>
                ) : entry.msg}
              </div>
              <span className="decision-confidence" title={t("Confidence")}>
                <span className="sr-only">{t("Confidence")} </span>
                {entry.confidence === null ? "—" : formatConfidence(entry.confidence)}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <div className="empty-log">
          <Clock3 size={17} />
          <span>{t(entries.length ? "No decisions match these filters." : "Decisions appear here as the pipeline runs.")}</span>
        </div>
      )}
    </section>
  );
}
