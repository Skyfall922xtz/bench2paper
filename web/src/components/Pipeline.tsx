import { Activity, Check, CircleAlert, Clock3, ListFilter, LoaderCircle } from "lucide-react";

import { formatConfidence, formatMeasure, stages } from "../model";
import type { JobEvent, JobSnapshot, Stage, StageStatus } from "../model";

interface PipelineProps {
  job: JobSnapshot | null;
  pending: boolean;
  reconnecting: boolean;
}

export function Pipeline({ job, pending, reconnecting }: PipelineProps) {
  const latest = new Map<Stage, JobEvent>();
  for (const event of job?.events ?? []) latest.set(event.stage, event);
  const completed = stages.filter(({ id }) => latest.get(id)?.status === "complete").length;
  const jobState = job?.status === "complete" ? "Complete" :
    job?.status === "failed" ? "Stopped" :
    reconnecting ? "Reconnecting" :
    pending ? "In progress" : "Ready";

  return (
    <aside className="panel pipeline-panel" aria-labelledby="pipeline-heading">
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
  const entries = job?.result?.decisions ?? job?.events ?? [];
  return (
    <section className="panel decision-panel" aria-labelledby="decision-heading">
      <div className="panel-heading">
        <span className="panel-icon"><ListFilter size={19} /></span>
        <div>
          <h2 id="decision-heading">Decision log</h2>
          <p>Assumptions, transformations, and confidence</p>
        </div>
        <span className="count-tag">{entries.length} entries</span>
      </div>

      {entries.length ? (
        <ol className="decisions" aria-label="Analysis decisions">
          {entries.map((entry, index) => (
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
          <span>Decisions appear here as the pipeline runs.</span>
        </div>
      )}
    </section>
  );
}
