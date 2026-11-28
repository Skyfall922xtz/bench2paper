import type { JobSnapshot, Template } from "./model";
import { isStandaloneDemo, standaloneExamples, standaloneRun } from "./standalone";

interface DemoFile {
  name: string;
  url: string;
}

export class RequestError extends Error {
  constructor(readonly status: number, readonly detail?: string) {
    super(detail ?? `The server could not complete the request (HTTP ${status}).`);
  }
}

async function checkResponse(response: Response) {
  if (response.ok) return response;

  const payload: unknown = await response.json().catch(() => null);
  const detail = payload && typeof payload === "object" && "detail" in payload ? payload.detail : null;
  if (typeof detail === "string" && detail.trim()) throw new RequestError(response.status, detail);
  if (Array.isArray(detail)) {
    const errors = detail.flatMap((entry: unknown) =>
      entry && typeof entry === "object" && "msg" in entry && typeof entry.msg === "string" && entry.msg.trim()
        ? [entry.msg] : [],
    );
    if (errors.length) throw new RequestError(response.status, errors.join(". "));
  }
  throw new RequestError(response.status);
}

export async function getHealth(signal: AbortSignal): Promise<{ status: string; demo_mode: boolean }> {
  if (isStandaloneDemo) return { status: "ok", demo_mode: true };
  const response = await checkResponse(await fetch("/health", { signal, cache: "no-store" }));
  return response.json();
}

export async function createJob(files: File[], template: Template, signal: AbortSignal): Promise<JobSnapshot> {
  if (isStandaloneDemo) {
    const run = await standaloneRun(files, template, signal);
    if (run) return run;
    throw new RequestError(422, "This standalone demo replays its built-in files. Select Load example files to continue.");
  }

  const form = new FormData();
  for (const file of files) form.append("files", file, file.name);
  form.set("template", template);

  const response = await checkResponse(await fetch("/jobs", { method: "POST", body: form, signal }));
  return response.json();
}

export async function getJob(jobId: string, signal: AbortSignal): Promise<JobSnapshot> {
  const response = await checkResponse(await fetch(`/jobs/${encodeURIComponent(jobId)}`, { signal, cache: "no-store" }));
  return response.json();
}

export async function getDemoFiles(signal: AbortSignal) {
  if (isStandaloneDemo) return standaloneExamples();
  const response = await checkResponse(await fetch("/demo-files", { signal }));
  const { files }: { files: DemoFile[] } = await response.json();
  if (!files.length) throw new RequestError(response.status, "The server returned an empty example set.");

  return Promise.all(files.map(async ({ name, url }) => {
    const response = await checkResponse(await fetch(url, { signal }));
    const content = await response.blob();
    return new File([content], name, { type: content.type });
  }));
}
