import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "./api";
import { ApiError } from "./api";
import type { DatasetSummary, LlmStatus } from "./api";
import { Sidebar } from "./components/Sidebar";
import { SpecPanel } from "./components/SpecPanel";
import { ResultView } from "./components/ResultView";
import { DEMO_DATASETS } from "./demo/datasets";
import {
  describeColumns,
  runSpec,
  type ColumnInfo,
  type RunResult,
  type SpecLike,
  type Table,
} from "./demo/engine";
import { DEFAULT_SPEC, presetList, type Preset } from "./demo/presets";

const DEMO = import.meta.env.VITE_DEMO_MODE === "static";
const DEMO_TABLES: Record<string, Table> = Object.fromEntries(
  DEMO_DATASETS.map((dataset) => [dataset.id, dataset.table]),
);

interface Problem {
  message: string;
  step?: number | null;
  code?: string;
}

const toProblem = (error: unknown): Problem => {
  if (error instanceof ApiError) {
    return { message: error.message, step: error.step, code: error.code };
  }
  if (error instanceof Error) return { message: error.message };
  return { message: "Something unexpected went wrong." };
};

const pretty = (value: unknown) => JSON.stringify(value, null, 2);

export default function App() {
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [columns, setColumns] = useState<ColumnInfo[]>([]);
  const [specText, setSpecText] = useState(pretty(DEFAULT_SPEC));
  const [result, setResult] = useState<RunResult | null>(null);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState(false);
  const [llm, setLlm] = useState<LlmStatus | null>(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [rationale, setRationale] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [stale, setStale] = useState(false);

  const lastRun = useRef("");
  const ticket = useRef(0);

  const execute = useCallback(async (text: string, datasetId: string) => {
    if (!datasetId) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch (error) {
      setProblem({ message: `Spec is not valid JSON: ${(error as Error).message}` });
      return;
    }

    const current = ++ticket.current;
    setBusy(true);
    setProblem(null);
    try {
      const outcome = DEMO
        ? runSpec(DEMO_TABLES[datasetId] ?? { columns: [], rows: [] }, parsed as SpecLike, DEMO_TABLES)
        : await api.runSpec(datasetId, parsed, 200);
      if (current !== ticket.current) return;
      setResult(outcome);
      lastRun.current = text;
      setStale(false);
    } catch (error) {
      if (current !== ticket.current) return;
      setResult(null);
      setProblem(toProblem(error));
    } finally {
      if (current === ticket.current) setBusy(false);
    }
  }, []);

  const selectDataset = useCallback(
    async (id: string) => {
      setSelectedId(id);
      setProblem(null);
      setResult(null);
      setRationale(null);
      const preset = presetList(id)[0];
      const text = pretty(preset?.spec ?? { steps: [] });
      setSpecText(text);

      if (DEMO) {
        const found = DEMO_DATASETS.find((dataset) => dataset.id === id);
        setColumns(found ? describeColumns(found.table) : []);
        await execute(text, id);
        return;
      }

      try {
        const detail = await api.getDataset(id);
        setColumns(detail.columns ?? []);
        await execute(text, id);
      } catch (error) {
        setProblem(toProblem(error));
      }
    },
    [execute],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (DEMO) {
          const list: DatasetSummary[] = DEMO_DATASETS.map((dataset) => ({
            id: dataset.id,
            name: dataset.label,
            kind: "sample",
            description: dataset.description,
            rows: dataset.table.rows.length,
            columns: describeColumns(dataset.table),
          }));
          if (cancelled) return;
          setDatasets(list);
          const first = list.find((dataset) => dataset.id === "orders") ?? list[0];
          if (first) await selectDataset(first.id);
          return;
        }

        const [status, list] = await Promise.all([api.health(), api.listDatasets()]);
        if (cancelled) return;
        setLlm(status.llm);
        setDatasets(list);
        const first = list.find((dataset) => dataset.id === "orders") ?? list[0];
        if (first) {
          await selectDataset(first.id);
        } else {
          setProblem({ message: "No datasets found. Upload a CSV to get started." });
        }
      } catch (error) {
        if (!cancelled) setProblem(toProblem(error));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selectDataset]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        void execute(specText, selectedId);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [execute, specText, selectedId]);

  const activeDataset = datasets.find((dataset) => dataset.id === selectedId);

  const run = () => void execute(specText, selectedId);

  const format = () => {
    try {
      setSpecText(pretty(JSON.parse(specText)));
      setProblem(null);
    } catch (error) {
      setProblem({ message: `Spec is not valid JSON: ${(error as Error).message}` });
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(specText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setProblem({ message: "Clipboard access was blocked by the browser." });
    }
  };

  const applyPreset = (preset: Preset) => {
    const text = pretty(preset.spec);
    setSpecText(text);
    setRationale(null);
    void execute(text, selectedId);
  };

  const ask = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!question.trim() || !selectedId) return;
    setAsking(true);
    setProblem(null);
    setRationale(null);
    try {
      const outcome = await api.plan(selectedId, question.trim());
      const text = pretty(outcome.spec);
      setSpecText(text);
      setResult(outcome.result);
      lastRun.current = text;
      setStale(false);
      setRationale(
        outcome.rationale ?? `Drafted by ${outcome.provider}/${outcome.model}`,
      );
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setAsking(false);
    }
  };

  const upload = async (file: File) => {
    setUploading(true);
    setProblem(null);
    try {
      const dataset = await api.uploadDataset(file);
      const list = await api.listDatasets();
      setDatasets(list);
      await selectDataset(dataset.id);
    } catch (error) {
      setProblem(toProblem(error));
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <svg viewBox="0 0 32 32" aria-hidden="true" className="brand-mark">
            <g stroke="currentColor" strokeWidth="1.4" fill="none" opacity="0.75">
              <path d="M9 6v20M16 6v20M23 6v20M5 9h22M5 16h22M5 23h22" />
            </g>
            <circle cx="16" cy="16" r="3" fill="currentColor" />
          </svg>
          <span className="brand-name">Gridloom</span>
          <span className="brand-tag">tabular workbench</span>
        </div>
        <div className="topbar-right">
          <span className={`mode ${DEMO ? "is-demo" : "is-api"}`}>
            <span className="mode-dot" />
            {DEMO ? "Static demo" : "Local API"}
          </span>
          <span className="version">v0.1.0</span>
        </div>
      </header>

      <div className="shell">
        <Sidebar
          datasets={datasets}
          selectedId={selectedId}
          onSelect={(id) => void selectDataset(id)}
          columns={columns}
          demo={DEMO}
          llm={llm}
          onUpload={(file) => void upload(file)}
          uploading={uploading}
        />

        <main className="workspace">
          <div className="workspace-head">
            <div>
              <h1>{activeDataset?.name ?? "No dataset selected"}</h1>
              <p className="workspace-sub">
                {activeDataset?.description ??
                  (DEMO ? "Pick a dataset to start." : "Start the API, then pick a dataset.")}
              </p>
            </div>
            {DEMO && (
              <p className="demo-note">
                Everything runs in this tab. No keys, no uploads, no requests.
              </p>
            )}
          </div>

          {!DEMO && llm?.ready && (
            <form className="ask" onSubmit={ask}>
              <input
                className="ask-input"
                placeholder="Ask for a spec — e.g. revenue by region for paid orders"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                aria-label="Ask for a pipeline in plain English"
              />
              <button className="btn primary" type="submit" disabled={asking || busy}>
                {asking ? "Drafting…" : "Draft spec"}
              </button>
            </form>
          )}

          {!DEMO && llm && !llm.ready && (
            <p className="hint">
              Natural-language drafting is off. Set <code>GRIDLOOM_LLM_PROVIDER</code> and
              restart the API to enable it; the engine works without it.
            </p>
          )}

          {rationale && (
            <p className="notice info">
              <strong>Drafted spec.</strong> {rationale}
            </p>
          )}

          {problem && (
            <div className="error-banner" role="alert">
              <span className="error-tag">
                {problem.code === "llm_error" ? "LLM" : "Error"}
                {problem.step !== null && problem.step !== undefined && (
                  <span className="error-step">step {problem.step + 1}</span>
                )}
              </span>
              <span className="error-text">{problem.message}</span>
            </div>
          )}

          <SpecPanel
            value={specText}
            onChange={(next) => {
              setSpecText(next);
              setStale(next !== lastRun.current);
            }}
            onRun={run}
            onFormat={format}
            onCopy={() => void copy()}
            running={busy}
            presets={presetList(selectedId)}
            onPreset={applyPreset}
            copied={copied}
            demo={DEMO}
          />

          <ResultView result={result} stale={stale && Boolean(result)} />
        </main>
      </div>
    </div>
  );
}
