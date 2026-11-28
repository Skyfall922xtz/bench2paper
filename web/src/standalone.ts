import type { JobSnapshot, Template } from "./model";

interface EmbeddedAsset {
  type: string;
  base64: string;
}

interface EmbeddedRun {
  snapshot: JobSnapshot;
  files: Record<string, string>;
}

interface EmbeddedDemo {
  fixtures: Record<string, string>;
  runs: Record<string, EmbeddedRun>;
  assets: Record<string, EmbeddedAsset>;
}

const element = document.getElementById("bench2paper-demo-data");
const demo: EmbeddedDemo | undefined = element?.textContent ? JSON.parse(element.textContent) : undefined;
const artifactUrls = new Map<string, string>();
const runsById = new Map(Object.values(demo?.runs ?? {}).map(run => [run.snapshot.job_id, run]));

export const isStandaloneDemo = demo !== undefined;

function decode(base64: string) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

export function standaloneExamples() {
  if (!demo) throw new Error("Standalone example data is unavailable.");
  return Object.entries(demo.fixtures).map(([name, key]) => {
    const asset = demo.assets[key]!;
    return new File([decode(asset.base64)], name, { type: asset.type });
  });
}

export async function standaloneRun(files: File[], template: Template, signal: AbortSignal) {
  if (!demo) return undefined;
  const data = demo;
  const names = files.map(file => file.name).sort();
  const run = data.runs[JSON.stringify([template, names])];
  if (!run) return undefined;

  for (const file of files) {
    const key = data.fixtures[file.name];
    const asset = key && data.assets[key];
    if (!asset) return undefined;
    const original = decode(asset.base64);
    if (file.size !== original.length) return undefined;
    const bytes = new Uint8Array(await file.arrayBuffer());
    signal.throwIfAborted();
    if (!bytes.every((byte, index) => byte === original[index])) return undefined;
  }
  return run.snapshot;
}

export function standaloneArtifactUrl(jobId: string, filename: string) {
  const key = runsById.get(jobId)?.files[filename];
  if (!key) return undefined;
  const cached = artifactUrls.get(key);
  if (cached) return cached;
  const asset = demo?.assets[key];
  if (!asset) return undefined;
  const url = URL.createObjectURL(new Blob([decode(asset.base64)], { type: asset.type }));
  artifactUrls.set(key, url);
  return url;
}
