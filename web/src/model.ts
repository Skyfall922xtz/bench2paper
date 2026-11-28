export const stages = [
  { id: "ingest", label: "Ingest" },
  { id: "schema", label: "Schema" },
  { id: "design", label: "Design" },
  { id: "stats", label: "Statistics" },
  { id: "figure", label: "Figures" },
  { id: "paper", label: "Paper" },
  { id: "bundle", label: "Bundle" },
] as const;

export const templates = [
  { id: "nature", label: "Nature" },
  { id: "acs", label: "ACS" },
  { id: "ieee", label: "IEEE" },
] as const;

export const tabs = ["Data", "Design", "Stats", "Paper", "Compliance", "Bundle"] as const;

export type Stage = (typeof stages)[number]["id"];
export type Template = (typeof templates)[number]["id"];
export type Tab = (typeof tabs)[number];
export type Cell = string | number | boolean | null;
export type StageStatus = "pending" | "running" | "complete" | "failed";
export type JobStatus = "queued" | "running" | "complete" | "failed";

export interface Decision {
  stage: Stage;
  msg: string;
  confidence: number | null;
}

export interface JobEvent extends Decision {
  job_id: string;
  status: StageStatus;
}

export interface Column {
  name: string;
  role: string;
  dtype: string;
  unit: string | null;
  confidence: number | null;
}

export interface Comparison {
  test: string;
  statistic: number | null;
  p_value: number | null;
  n: number;
  unit: string;
  estimate: number | null;
  ci: [number, number] | null;
  df: number | null;
}

export interface DatasetResult {
  filename: string;
  row_count: number;
  preview: Record<string, Cell>[];
  columns: Column[];
  design: {
    outcome: string;
    factors: Record<string, Cell[]>;
    replication: { unit: string; independent_n: number; observations: number; paired: boolean };
    test_family: string;
    summary: string;
  };
  stats: {
    primary: Comparison;
    alt: Comparison | null;
    notes: string[];
  };
  figure: {
    template: Template;
    title: string;
    artifacts: Record<string, string>;
    spec: Record<string, unknown>;
  };
  report: {
    methods: string;
    results: string;
    caption: string;
    compliance: { rule: string; passed: boolean; detail: string }[];
  };
  bundle: { archive: string; manifest: string; input_sha256: string };
}

export interface JobResult {
  datasets: DatasetResult[];
  decisions: Decision[];
  template: Template;
  stage_timings_ms: Record<Stage, number>;
}

export interface JobSnapshot {
  job_id: string;
  status: JobStatus;
  template: Template;
  source: "live" | "cache" | "demo";
  result: JobResult | null;
  error: string | null;
  events: JobEvent[];
}

const countFormat = new Intl.NumberFormat();
const measureFormat = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 4 });

export const formatCount = (value: number) => countFormat.format(value);
export const formatMeasure = (value: number | null) => value === null ? "Unavailable" : measureFormat.format(value);
export const formatConfidence = (value: number) => `${Math.round(value * 100)}%`;

export function artifactUrl(jobId: string, path: string) {
  const encodedPath = path.split("/").map(encodeURIComponent).join("/");
  return `/artifacts/${encodeURIComponent(jobId)}/${encodedPath}`;
}
