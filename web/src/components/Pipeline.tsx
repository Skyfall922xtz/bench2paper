import { useState } from "react";
import { Activity, Check, CircleAlert, Clock3, ListFilter, LoaderCircle, Search } from "lucide-react";

import { formatConfidence, formatMeasure, latestStageEvents, stages } from "../model";
import type { JobSnapshot, StageStatus } from "../model";

interface PipelineProps {
  job: JobSnapshot | null;
  pending: boolean;
  reconnecting: boolean;
}

export function Pipeline({ job, pending, reconnecting }: PipelineProps) {
  const latest = latestStageEvents(job?.events ?? []);
  const completed = stages.filter(({ id }) => latest.get(id)?.status === "complete").length;
  const jobState = job?.status === "complete" ? "Complete" :
    job?.status === "failed" ? "Stopped" :
    reconnecting ? "Reconnecting" :
    pending ? "In progress" : "Ready";

  return (
    <aside id="pipeline" className="panel pipeline-panel" aria-labelledby="pipeline-heading">
      <div className="panel-heading">
        <span className="panel-icon"><Activity size={19} /></span>
        <div>
          <h2 id="pipeline-heading">Pipeline</h2>
          <p>{completed} of {stages.length} stages complete</p>
        </div>
        <span className={`pill pill-${job?.status ?? "idle"}`} role="status">
          <span className="pill-dot" />{jobState}
        </span>
      </div>

      <div className="progress-track" role="progressbar" aria-label="Pipeline stages complete" aria-valuemin={0} aria-valuemax={stages.length} aria-valuenow={completed}>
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
              <span>{label}</span>
              <span className={duration === undefined ? "stage-status" : "stage-status stage-duration"}>{duration !== undefined ? `${formatMeasure(duration)} ms` : status}</span>
            </li>
          );
        })}
      </ol>
    </aside>
  );
}

export function DecisionLog({ job }: Pick<PipelineProps, "job">) {
  const [query, setQuery] = useState("");
  const [stage, setStage] = useState("");
  const entries = job?.result?.decisions ?? job?.events ?? [];
  const search = query.trim().toLowerCase();
  const stageOptions = [...new Set(entries.map(entry => entry.stage))];
  const selectedStage = stageOptions.includes(stage) ? stage : "";
  const visibleEntries = entries.map((entry, index) => ({ entry, index })).filter(({ entry }) => {
    const text = "what" in entry ? `${entry.what} ${entry.why} ${entry.alternatives.join(" ")}` : entry.msg;
    return (!selectedStage || entry.stage === selectedStage) && (!search || text.toLowerCase().includes(search));
  });
  return (
    <section className="panel decision-panel" aria-labelledby="decision-heading">
      <div className="panel-heading">
        <span className="panel-icon"><ListFilter size={19} /></span>
        <div>
          <h2 id="decision-heading">Decision log</h2>
          <p>Assumptions, transformations, and confidence</p>
        </div>
        <span className="count-tag">{visibleEntries.length === entries.length ? `${entries.length} entries` : `${visibleEntries.length} of ${entries.length}`}</span>
      </div>

      {entries.length ? (
        <div className="log-filters">
          <label className="log-search"><Search size={15} aria-hidden="true" /><input aria-label="Search decisions" type="search" placeholder="Search decisions" value={query} onChange={event => setQuery(event.target.value)} /></label>
          <select aria-label="Filter decisions by stage" value={selectedStage} onChange={event => setStage(event.target.value)}>
            <option value="">All stages</option>
            {stageOptions.map(name => <option key={name} value={name}>{stages.find(item => item.id === name)?.label ?? name}</option>)}
          </select>
        </div>
      ) : null}
      {visibleEntries.length ? (
        <ol className="decisions" aria-label="Analysis decisions">
          {visibleEntries.map(({ entry, index }) => (
            <li key={index}>
              <span className="decisions-stage">{stages.find(stage => stage.id === entry.stage)?.label ?? entry.stage}</span>
              <div className="decision-content">
                {"what" in entry ? (
                  <>
                    <strong>{entry.what}</strong>
                    {entry.why ? <p>{entry.why}</p> : null}
                    {entry.alternatives.length ? (
                      <details><summary>Alternatives</summary><ul>{entry.alternatives.map(option => <li key={option}>{option}</li>)}</ul></details>
                    ) : null}
                  </>
                ) : entry.msg}
              </div>
              <span className="decision-confidence" title="Confidence">
                {entry.confidence === null ? "—" : formatConfidence(entry.confidence)}
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <div className="empty-log">
          <Clock3 size={17} />
          <span>{entries.length ? "No decisions match these filters." : "Decisions appear here as the pipeline runs."}</span>
        </div>
      )}
    </section>
  );
}
