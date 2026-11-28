import { useEffect, useRef, useState } from "react";

import { createJob, getJob, RequestError } from "./api";
import type { JobEvent, JobSnapshot, Template } from "./model";

const isTerminal = (job: JobSnapshot) => job.status === "complete" || job.status === "failed";
const sameEvent = (first: JobEvent | undefined, next: JobEvent) =>
  first?.stage === next.stage && first.status === next.status &&
  first.msg === next.msg && first.confidence === next.confidence;

export function useJob() {
  const [job, setJob] = useState<JobSnapshot | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const dispose = useRef<(() => void) | null>(null);

  useEffect(() => () => dispose.current?.(), []);

  async function start(files: File[], template: Template) {
    dispose.current?.();

    const controller = new AbortController();
    const { signal } = controller;
    let stream: EventSource | undefined;
    let watchTimer: number | undefined;
    let fetching = false;
    let snapshot: JobSnapshot;

    function stopWatching() {
      stream?.close();
      window.clearTimeout(watchTimer);
      watchTimer = undefined;
    }

    dispose.current = () => {
      controller.abort();
      stopWatching();
    };

    function receive(next: JobSnapshot) {
      snapshot = next;
      setJob(next);
      if (isTerminal(next)) {
        stopWatching();
        setReconnecting(false);
        setPending(false);
        if (next.status === "failed") setError(next.error ?? "The analysis could not be completed.");
      }
    }

    function scheduleRefresh() {
      if (watchTimer === undefined && !signal.aborted && !isTerminal(snapshot)) {
        watchTimer = window.setTimeout(() => {
          watchTimer = undefined;
          void refresh();
        }, 1500);
      }
    }

    async function refresh() {
      if (signal.aborted || fetching || isTerminal(snapshot)) return;
      fetching = true;
      try {
        const next = await getJob(snapshot.job_id, signal);
        if (!signal.aborted) {
          // Buffered stream messages may arrive while a snapshot is being fetched.
          receive(next.events.length < snapshot.events.length ? { ...next, events: snapshot.events } : next);
        }
      } catch (reason) {
        if (!signal.aborted) {
          if (reason instanceof RequestError && reason.status === 404) {
            receive({ ...snapshot, status: "failed", error: reason.message });
          } else {
            setReconnecting(true);
          }
        }
      } finally {
        fetching = false;
        if (!isTerminal(snapshot)) scheduleRefresh();
      }
    }

    setPending(true);
    setError(null);
    setReconnecting(false);
    setJob(null);

    try {
      const initial = await createJob(files, template, signal);
      if (signal.aborted) return;

      receive(initial);
      if (isTerminal(initial)) return;

      let eventIndex = 0;
      stream = new EventSource(`/jobs/${encodeURIComponent(initial.job_id)}/events`);
      stream.onopen = () => setReconnecting(false);
      stream.onmessage = (message: MessageEvent<string>) => {
        let event: JobEvent;
        try {
          event = JSON.parse(message.data);
        } catch {
          scheduleRefresh();
          return;
        }
        if (signal.aborted || event.job_id !== initial.job_id || isTerminal(snapshot)) return;

        // Use the server sequence when present and allow unnumbered replay from zero.
        const sequence = Number(message.lastEventId);
        const index = sequence > 0 ? sequence - 1 : eventIndex;
        eventIndex = index + 1;
        const existing = snapshot.events[index];
        if (sameEvent(existing, event)) return;
        if (index !== snapshot.events.length) {
          scheduleRefresh();
          return;
        }
        receive({ ...snapshot, status: "running", events: [...snapshot.events, event] });
      };

      stream.addEventListener("done", () => {
        stream?.close();
        void refresh();
      });
      stream.onerror = () => {
        if (signal.aborted || isTerminal(snapshot)) return;
        setReconnecting(true);
        scheduleRefresh();
      };
    } catch (reason) {
      if (signal.aborted) return;
      stopWatching();
      setPending(false);
      setError(reason instanceof Error ? reason.message : "Could not start the analysis.");
    }
  }

  return { job, pending, error, reconnecting, start };
}
