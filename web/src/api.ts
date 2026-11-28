import type { JobSnapshot, Template } from "./model";

interface DemoFile {
  name: string;
  url: string;
}

export class RequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function checkResponse(response: Response) {
  if (response.ok) return response;

  const payload: { detail?: unknown } = await response.json().catch(() => ({}));
  if (typeof payload.detail === "string") throw new RequestError(payload.detail, response.status);
  if (Array.isArray(payload.detail)) {
    const errors = payload.detail.map((entry: { msg?: string }) => entry.msg).filter(Boolean);
    if (errors.length) throw new RequestError(errors.join(". "), response.status);
  }
  throw new RequestError(`The server could not complete the request (HTTP ${response.status}).`, response.status);
}

export async function createJob(files: File[], template: Template, signal: AbortSignal): Promise<JobSnapshot> {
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
  const response = await checkResponse(await fetch("/demo-files", { signal }));
  const { files }: { files: DemoFile[] } = await response.json();
  if (!files.length) throw new Error("The server returned an empty example set.");

  return Promise.all(files.map(async ({ name, url }) => {
    const response = await checkResponse(await fetch(url, { signal }));
    const content = await response.blob();
    return new File([content], name, { type: content.type });
  }));
}
