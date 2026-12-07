import type { Cell, ColumnInfo, Row, RunResult } from "./demo/engine";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export interface LlmStatus {
  provider: string;
  model: string;
  ready: boolean;
  api_key_configured: boolean;
}

export interface Health {
  status: string;
  name: string;
  version: string;
  llm: LlmStatus;
  datasets: number;
}

export interface DatasetSummary {
  id: string;
  name: string;
  kind: "sample" | "upload" | "file" | string;
  description: string;
  rows?: number;
  columns?: ColumnInfo[];
}

export interface DatasetDetail extends DatasetSummary {
  preview: { columns: string[]; rows: Row[] };
}

export class ApiError extends Error {
  code: string;
  step?: number | null;

  constructor(message: string, code = "api_error", step: number | null = null) {
    super(message);
    this.code = code;
    this.step = step;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, init);
  } catch {
    throw new ApiError(
      "Cannot reach the Gridloom API. Start it with `gridloom serve` on port 8000.",
      "network_error",
    );
  }
  if (response.status === 204) return undefined as T;
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (payload as any)?.error;
    throw new ApiError(
      error?.message ?? `request failed with HTTP ${response.status}`,
      error?.code ?? "http_error",
      error?.step ?? null,
    );
  }
  return payload as T;
}

export const health = () => request<Health>("/api/health");

export const listDatasets = async (): Promise<DatasetSummary[]> => {
  const payload = await request<{ datasets: DatasetSummary[] }>("/api/datasets");
  return payload.datasets;
};

export const getDataset = (id: string) =>
  request<DatasetDetail>(`/api/datasets/${encodeURIComponent(id)}`);

interface RunPayload {
  rows: Row[];
  row_count: number;
  input_rows: number;
  columns: ColumnInfo[];
  elapsed_ms: number;
  steps: { index: number; op: string; rows_out: number; ms: number }[];
  warnings: string[];
}

const toResult = (payload: RunPayload): RunResult => ({
  table: { columns: payload.columns.map((column) => column.name), rows: payload.rows },
  rows: payload.rows,
  columns: payload.columns,
  rowCount: payload.row_count,
  inputRows: payload.input_rows,
  elapsedMs: payload.elapsed_ms,
  steps: payload.steps.map((step) => ({
    index: step.index,
    op: step.op,
    rows_out: step.rows_out,
    ms: step.ms,
  })),
  warnings: payload.warnings ?? [],
});

export const runSpec = async (
  dataset: string,
  spec: unknown,
  previewLimit = 200,
): Promise<RunResult> => {
  const payload = await request<RunPayload>("/api/run", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dataset, spec, preview_limit: previewLimit }),
  });
  return toResult(payload);
};

export interface PlanOutcome {
  result: RunResult;
  rationale: string | null;
  provider: string;
  model: string;
  spec: unknown;
}

export const plan = async (dataset: string, question: string): Promise<PlanOutcome> => {
  const payload = await request<RunPayload & { plan: any }>("/api/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dataset, question, preview_limit: 200 }),
  });
  return {
    result: toResult(payload),
    rationale: payload.plan?.rationale ?? null,
    provider: payload.plan?.provider ?? "",
    model: payload.plan?.model ?? "",
    spec: payload.plan?.spec,
  };
};

export const uploadDataset = async (file: File): Promise<DatasetSummary> => {
  const body = new FormData();
  body.append("file", file);
  return request<DatasetSummary>("/api/datasets", { method: "POST", body });
};

export type { Cell, ColumnInfo, Row, RunResult };
