import { useEffect, useRef, useState } from "react";

import { createJob, getJob, RequestError } from "./api";
import type { JobEvent, JobSnapshot, Template } from "./model";

const snapshotInterval = 5_000;
const reconnectInterval = 1_500;
const snapshotTimeout = 8_000;

const isTerminal = (job: JobSnapshot) => job.status === "complete" || job.status === "failed";
const sameEvent = (first: JobEvent | undefined, next: JobEvent) =>
  first?.stage === next.stage && first.status === next.status &&
  first.msg === next.msg && first.confidence === next.confidence;

export function useJob() {
  const [job, setJob] = useState<JobSnapshot | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | RequestError | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const dispose = useRef<(() => void) | null>(null);

  useEffect(() => () => dispose.current?.(), []);

  async function start(files: File[], template: Template) {
    dispose.current?.();

    const controller = new AbortController();
    const { signal } = controller;
    let stream: EventSource | undefined;
    let watchTimer: number | undefined;
    let watchDeadline = 0;
    let fetching = false;
    let fastRefresh = false;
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

    function receive(next: JobSnapshot, requestError?: RequestError) {
      snapshot = next;
      setJob(next);
      if (isTerminal(next)) {
        stopWatching();
        setReconnecting(false);
        setPending(false);
        if (next.status === "failed") setError(requestError ?? next.error ?? "The analysis could not be completed.");
      }
    }

    function scheduleRefresh(delay: number) {
      if (signal.aborted || isTerminal(snapshot)) return;
      const deadline = performance.now() + delay;
      if (watchTimer !== undefined && watchDeadline <= deadline) return;
      window.clearTimeout(watchTimer);
      watchDeadline = deadline;
      watchTimer = window.setTimeout(() => {
        watchTimer = undefined;
        void refresh();
      }, delay);
    }

    async function refresh() {
      if (signal.aborted || fetching || isTerminal(snapshot)) return;
      fetching = true;
      try {
        const next = await getJob(snapshot.job_id, AbortSignal.any([signal, AbortSignal.timeout(snapshotTimeout)]));
        if (!signal.aborted && !isTerminal(snapshot)) {
          // Stream events may arrive after the server took this snapshot.
          if (isTerminal(next) || next.events.length >= snapshot.events.length) receive(next);
          if (stream?.readyState === EventSource.OPEN) fastRefresh = false;
          setReconnecting(false);
        }
      } catch (reason) {
        if (!signal.aborted && !isTerminal(snapshot)) {
          if (reason instanceof RequestError && reason.status === 404) {
            receive({ ...snapshot, status: "failed" }, reason);
          } else {
            fastRefresh = true;
            setReconnecting(true);
          }
        }
      } finally {
        fetching = false;
        scheduleRefresh(fastRefresh ? reconnectInterval : snapshotInterval);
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
      stream.onopen = () => {
        if (signal.aborted || isTerminal(snapshot)) return;
        fastRefresh = false;
        setReconnecting(false);
      };
      scheduleRefresh(snapshotInterval);
      stream.onmessage = (message: MessageEvent<string>) => {
        let event: JobEvent;
        try {
          event = JSON.parse(message.data);
        } catch {
          scheduleRefresh(reconnectInterval);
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
          scheduleRefresh(reconnectInterval);
          return;
        }
        receive({ ...snapshot, status: "running", events: [...snapshot.events, event] });
        setReconnecting(false);
      };

      stream.addEventListener("done", () => {
        stream?.close();
        fastRefresh = true;
        void refresh();
      });
      stream.onerror = () => {
        if (signal.aborted || isTerminal(snapshot)) return;
        fastRefresh = true;
        setReconnecting(true);
        scheduleRefresh(reconnectInterval);
      };
    } catch (reason) {
      if (signal.aborted) return;
      stopWatching();
      setPending(false);
      setError(reason instanceof RequestError ? reason : "Could not start the analysis.");
    }
  }

  return { job, pending, error, reconnecting, start };
}
