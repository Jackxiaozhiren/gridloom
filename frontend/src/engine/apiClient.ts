/* HTTP + WebSocket adapter for the local FastAPI backend. */

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (payload as { error?: { message?: string; code?: string } } | null)?.error;
    throw new Error(detail?.message ?? `HTTP ${response.status}`);
  }
  return payload as T;
}

const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  health: () => request<Record<string, unknown>>("/api/health"),
  datasets: () => request<{ datasets: Array<Record<string, unknown>> }>("/api/datasets"),
  dataset: (id: string) => request<Record<string, any>>(`/api/datasets/${encodeURIComponent(id)}`),
  profile: (id: string) => request<Record<string, any>>(`/api/profile/${encodeURIComponent(id)}`),
  plan: (dataset: string, question: string) =>
    post<Record<string, any>>("/api/plan", { dataset, question }),
  runDag: (dataset: string, dag: unknown, heal = false) =>
    post<Record<string, any>>("/api/dag/run", { dataset, dag, heal }),
  hypothesis: (dataset: string, group_column: string, value_column: string) =>
    post<Record<string, any>>("/api/analysis/hypothesis", { dataset, group_column, value_column }),
  forecast: (dataset: string, column: string, season_length = 12, coverage = 0.9) =>
    post<Record<string, any>>("/api/analysis/forecast", {
      dataset,
      column,
      season_length,
      coverage,
    }),
  model: (dataset: string, target: string) =>
    post<Record<string, any>>("/api/analysis/model", { dataset, target }),
};

export async function exportReport(
  title: string,
  statements: string[],
  format: "py" | "ipynb" | "html",
): Promise<void> {
  const payload = await post<unknown>("/api/export", { title, statements, format });
  void payload;
}

export function streamRun(
  body: unknown,
  onEvent: (event: Record<string, unknown>) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws/run`);
    socket.onopen = () => socket.send(JSON.stringify(body));
    socket.onmessage = (message) => {
      try {
        const event = JSON.parse(String(message.data)) as Record<string, unknown>;
        onEvent(event);
        if (event.event === "done" || event.event === "failed") {
          socket.close();
          resolve();
        }
      } catch (error) {
        reject(error);
      }
    };
    socket.onerror = () => reject(new Error("WebSocket connection failed"));
  });
}
