import { isStandaloneDemo, standaloneArtifactUrl } from "./standalone";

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
  stage: string;
  what: string;
  why: string;
  confidence: number | null;
  alternatives: string[];
}

export interface JobEvent {
  job_id: string;
  stage: Stage;
  status: StageStatus;
  msg: string;
  confidence: number | null;
}

export function latestStageEvents(events: readonly JobEvent[]) {
  return new Map(events.map(event => [event.stage, event]));
}

export interface Column {
  name: string;
  role: "signal" | "time" | "dose" | "well" | "sample" | "replicate" | "factor" | "block" | "other";
  dtype: string;
  unit: string | null;
  confidence: number | null;
}

export interface ComplianceCheck {
  rule: string;
  passed: boolean;
  detail: string;
}

export interface AdapterValidation {
  adapter_id: string;
  proposal_source: string;
  confidence: number;
  yaml: string;
  checks: ComplianceCheck[];
}

interface Ingest {
  path: string;
  sha256: string;
  container: string;
  adapter_id: string;
  confidence: number;
  raw_metadata: Record<string, string>;
  adapter_validation?: AdapterValidation | null;
}

export type TestFamily =
  "t2" | "paired_t" | "wilcoxon" | "anova" | "kruskal" | "anova2" | "rm_anova" | "mixedlm" | "4pl" | "spearman";

export const testFamilyLabels: Record<TestFamily, string> = {
  t2: "Independent two-sample test",
  paired_t: "Paired t-test",
  wilcoxon: "Wilcoxon signed-rank test",
  anova: "One-way ANOVA",
  kruskal: "Kruskal–Wallis test",
  anova2: "Two-way ANOVA",
  rm_anova: "Repeated-measures ANOVA",
  mixedlm: "Mixed-effects model",
  "4pl": "Four-parameter logistic model",
  spearman: "Spearman rank correlation",
};

export interface Design {
  factors: Record<string, string[]>;
  response: string;
  response_unit: string | null;
  time_col: string | null;
  dose_col: string | null;
  pairing: boolean;
  subject_col: string | null;
  blocking: string | null;
  replication: {
    level: "biological" | "technical" | "unknown";
    subject_col: string | null;
    technical_col: string | null;
    n_bio: number;
    n_tech: number;
    nesting: string;
  };
  test_family: TestFamily;
}

interface Comparison {
  a: string;
  b: string;
  p: number;
  p_adj: number;
  test: string;
  significant: boolean;
}

interface FourPL {
  bottom: number;
  top: number;
  ec50: number;
  hill: number;
  r2: number;
  ec50_ci: [number, number] | null;
}

export interface Stats {
  test: string;
  statistic: number | null;
  df: number[];
  p: number | null;
  p_adj: number | null;
  correction: string | null;
  effect_name: string;
  effect_size: number | null;
  ci: [number, number] | null;
  assumptions: Record<string, boolean | number>;
  n_used: number;
  alt: Stats | null;
  notes: Record<string, string>;
  comparisons: Comparison[];
  dose_fit: FourPL | null;
  dose_unit: string | null;
  qc?: Record<string, number | null>;
  effects?: Record<string, Stats>;
  self_tests?: { passed: number; total: number } | null;
}

export interface Figure {
  id: string;
  kind: "line" | "box" | "violin" | "heatmap" | "4pl" | "paired";
  template: Template;
  width_mm: number;
  height_mm: number;
  dpi: number;
  caption: string;
  spec: Record<string, unknown>;
  files: Record<string, string>;
  buffer_sha256: string;
}

export interface Report {
  methods: string;
  results: string;
  captions: string[];
  compliance: ComplianceCheck[];
  stats_notes: Record<string, string>;
}

export interface BundleResult {
  archive: string;
  reproduce_py: string;
  requirements: string;
  input_hashes: Record<string, string>;
  figure_hashes: Record<string, string>;
  manifest: Record<string, unknown>;
  manifest_path?: string | null;
}

export interface DatasetResult {
  filename: string;
  row_count: number;
  preview: Record<string, Cell>[];
  columns: Column[];
  design: Design;
  stats: Stats;
  figure: Figure;
  report: Report;
  bundle: BundleResult;
  ingest: Ingest | null;
  figures?: Figure[];
}

export interface JobResult {
  datasets: DatasetResult[];
  decisions: Decision[];
  template: Template;
  stage_timings_ms: Partial<Record<Stage, number>>;
}

export interface SchemaClarification {
  kind: "schema_clarification";
  file: string;
  column: string;
}

export interface JobSnapshot {
  job_id: string;
  status: JobStatus;
  template: Template;
  source: "live" | "cache" | "demo";
  result: JobResult | null;
  error: string | null;
  issue?: SchemaClarification;
  events: JobEvent[];
}

// English and Simplified Chinese share these number separators.
const countFormat = new Intl.NumberFormat("en-US");
const measureFormat = new Intl.NumberFormat("en-US", { maximumSignificantDigits: 4 });

export const formatCount = (value: number) => countFormat.format(value);
export const formatMeasure = (value: number | null) =>
  value !== null && Number.isFinite(value) ? measureFormat.format(value) : "Unavailable";
export const formatPValue = (value: number | null) =>
  value !== null && Number.isFinite(value) ? Number(value.toPrecision(4)).toString() : "Unavailable";
export const displayLabel = (value: string) => value.charAt(0).toUpperCase() + value.slice(1).replaceAll("_", " ");
export const formatConfidence = (value: number) => `${Math.round(value * 100)}%`;

export function artifactUrl(jobId: string, path: string) {
  if (isStandaloneDemo) return standaloneArtifactUrl(jobId, path);
  const encodedPath = path.split("/").map(encodeURIComponent).join("/");
  return `/artifacts/${encodeURIComponent(jobId)}/${encodedPath}`;
}
