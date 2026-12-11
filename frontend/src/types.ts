export type Cell = string | number | boolean | null;
export type Row = Record<string, Cell>;

export interface ColumnStats {
  name: string;
  dtype: string;
  null_count?: number;
  distinct_count?: number;
  missing_ratio?: number;
  unique_ratio?: number;
  skewness?: number | null;
  kurtosis?: number | null;
  iqr_outlier_ratio?: number | null;
  mad_outlier_ratio?: number | null;
  warnings?: string[];
}

export interface DatasetProfile {
  rows: number;
  columns: ColumnStats[];
  warnings: string[];
}

export interface TableData {
  columns: string[];
  rows: Row[];
  profile?: DatasetProfile;
  source?: string;
}

export type NodeStatus = "queued" | "running" | "healing" | "cached" | "completed" | "failed";
export type NodeOp = "sql" | "hypothesis" | "forecast" | "model";

export interface GuardrailBadge {
  kind: "join" | "simpson" | "survivorship" | "small_sample" | "read_only";
  message: string;
}

export interface DagNodeModel {
  id: string;
  op: NodeOp;
  code: string;
  params: Record<string, unknown>;
  status?: NodeStatus;
  cached?: boolean;
  badges?: GuardrailBadge[];
  ms?: number;
  rows?: number;
}

export interface AuditEntry {
  time: string;
  level: "info" | "warn" | "error" | "success";
  text: string;
}

export interface TestResultData {
  name: string;
  statistic: number;
  p_value: number;
  adjusted_p_value?: number | null;
  effect_size: number;
  reason: string;
  ci_low?: number | null;
  ci_high?: number | null;
}

export interface Snapshot {
  dataset: string;
  rows: number;
  profile: DatasetProfile;
  hypothesis: { kind: string; result: TestResultData | { omnibus: TestResultData; posthoc: TestResultData[] } };
  forecast: {
    series_note: string;
    series_length: number;
    target_coverage: number;
    result: {
      selected_model: string;
      scores: Array<{ name: string; smape: number; rmse: number }>;
      target_coverage: number;
      empirical_coverage: number;
      mean_interval_width: number;
      points: Array<{ step: number; actual: number; predicted: number; lower: number; upper: number }>;
      split_sizes: number[];
    };
  };
  model: {
    task: string;
    feature_names: string[];
    global_importance: Array<{ feature: string; importance: number }>;
    shap_values: number[][];
    base_value: number;
    raw_predictions: number[];
    probabilities: number[][];
    waterfall: Array<{ feature: string; value: string; contribution: number }>;
    leakage_warnings: string[];
    cv_summary: Record<string, number>;
  };
  engine_version: string;
  reproduce_command: string;
}

export interface Manifest {
  engine_version: string;
  reproduce_command: string;
  generator: string;
  target_coverage: number;
  files: Record<string, { sha256: string; bytes: number }>;
  parquet_files: Record<string, { path: string; sha256: string; bytes: number; rows: number }>;
}
