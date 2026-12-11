import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChartPanel } from "./components/ChartPanel";
import { ChatCommandBar } from "./components/ChatCommandBar";
import { DataGrid } from "./components/DataGrid";
import { Icon } from "./components/Icons";
import { PipelineCanvas } from "./components/PipelineCanvas";
import { api, streamRun } from "./engine/apiClient";
import { downloadText, exportHtml, exportNotebook, exportPython } from "./engine/exporter";
import {
  initEngine,
  isReadOnlySql,
  loadParquet,
  profileTable,
  query,
  registerUpload,
} from "@wasm-engine";
import { DEMO_DATASETS, loadSnapshot, manifest } from "./demo/loadSnapshots";
import type {
  AuditEntry,
  DagNodeModel,
  DatasetProfile,
  GuardrailBadge,
  Row,
  Snapshot,
  TableData,
  TestResultData,
} from "./types";

const STATIC = import.meta.env.VITE_DEMO_MODE === "static";
const stamp = () => new Date().toLocaleTimeString([], { hour12: false });

function badgesForSql(sql: string): GuardrailBadge[] {
  const badges: GuardrailBadge[] = [];
  if (/\bjoin\b/i.test(sql)) badges.push({ kind: "join", message: "Check row inflation" });
  if (/\bwhere\b/i.test(sql)) badges.push({ kind: "survivorship", message: "Check dropped rows" });
  if (/\bgroup by\b/i.test(sql)) badges.push({ kind: "small_sample", message: "Check group size" });
  if (/\bcase when\b/i.test(sql)) badges.push({ kind: "simpson", message: "Check trend reversal" });
  return badges;
}

function numericFallback(columns: string[]): string {
  return columns.find((name) => /id|value|amount|price|score|mrr/i.test(name)) ?? columns[0] ?? "value";
}

function defaultNodes(tableName: string, columns: string[]): DagNodeModel[] {
  const text =
    columns.find((name) => /region|plan|status|channel|product/i.test(name)) ?? columns[0] ?? "value";
  const numeric =
    columns.find((name) => /amount|price|mrr|score|income|seats|quantity/i.test(name)) ??
    numericFallback(columns);
  return [
    {
      id: "source",
      op: "sql",
      code: `SELECT * FROM "${tableName}" LIMIT 5000`,
      params: {},
      status: "completed",
      cached: true,
    },
    {
      id: "aggregate",
      op: "sql",
      code: `SELECT "${text}", count(*) AS rows, avg(CAST("${numeric}" AS DOUBLE)) AS avg_value FROM "${tableName}" GROUP BY "${text}" ORDER BY rows DESC`,
      params: {},
      status: "queued",
      badges: badgesForSql(`GROUP BY "${text}"`),
    },
    {
      id: "hypothesis",
      op: "hypothesis",
      code: "{}",
      params: { group_column: text, value_column: numeric },
      status: "queued",
    },
    {
      id: "forecast",
      op: "forecast",
      code: "{}",
      params: { target: numeric, season_length: 12, coverage: 0.9 },
      status: "queued",
    },
    { id: "model", op: "model", code: "{}", params: { target: "target" }, status: "queued" },
  ];
}

function dagPayload(nodes: DagNodeModel[]) {
  return {
    nodes: nodes.map((node) => {
      if (node.op === "sql") return { id: node.id, op: "sql", kind: "clean", sql: node.code };
      if (node.op === "hypothesis") {
        return {
          id: node.id,
          op: "hypothesis",
          group_column: String(node.params.group_column ?? "group"),
          value_column: String(node.params.value_column ?? "value"),
        };
      }
      if (node.op === "forecast") {
        return {
          id: node.id,
          op: "forecast",
          target: String(node.params.target ?? "value"),
          season_length: Number(node.params.season_length ?? 12),
          coverage: Number(node.params.coverage ?? 0.9),
        };
      }
      return { id: node.id, op: "model", target: String(node.params.target ?? "target") };
    }),
    edges: [
      { source: "source", target: "aggregate" },
      { source: "aggregate", target: "hypothesis" },
      { source: "hypothesis", target: "forecast" },
      { source: "forecast", target: "model" },
    ],
  };
}

function firstStringColumn(table: TableData): string {
  return (
    table.columns.find((name) => /region|plan|status|channel|product/i.test(name)) ??
    table.columns[0] ??
    "value"
  );
}

function firstNumericColumn(table: TableData): string {
  return (
    table.columns.find((name) => table.rows.slice(0, 30).some((row) => typeof row[name] === "number")) ??
    table.columns[1] ??
    "value"
  );
}

export default function App() {
  const [datasets, setDatasets] = useState<Array<{ id: string; label: string }>>([]);
  const [selectedId, setSelectedId] = useState("");
  const [table, setTable] = useState<TableData>({ columns: [], rows: [] });
  const [profile, setProfile] = useState<DatasetProfile>({ rows: 0, columns: [], warnings: [] });
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [nodes, setNodes] = useState<DagNodeModel[]>([]);
  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [audit, setAudit] = useState<AuditEntry[]>([]);
  const [busy, setBusy] = useState(false);
  const [liveTest, setLiveTest] = useState<TestResultData | null>(null);
  const [liveForecast, setLiveForecast] = useState<Snapshot["forecast"]["result"] | null>(null);
  const [showProvenance, setShowProvenance] = useState(false);
  const cache = useRef(new Map<string, { code: string; table: TableData }>());

  const log = useCallback((text: string, level: AuditEntry["level"] = "info") => {
    setAudit((entries) => [...entries, { time: stamp(), level, text }].slice(-200));
  }, []);

  const setNodeStatus = useCallback((id: string, patch: Partial<DagNodeModel>) => {
    setNodes((items) => items.map((item) => (item.id === id ? { ...item, ...patch } : item)));
  }, []);

  const selectDataset = useCallback(
    async (id: string) => {
      if (!id) return;
      setBusy(true);
      setSelectedId(id);
      cache.current.clear();
      log(`Selected ${id}`, "info");
      try {
        let nextTable: TableData;
        let nextProfile: DatasetProfile;
        if (STATIC) {
          const meta = DEMO_DATASETS.find((item) => item.id === id);
          if (!meta) return;
          await initEngine();
          await loadParquet(id, `${import.meta.env.BASE_URL}${meta.parquet}`);
          nextProfile = await profileTable(id);
          nextTable = await query(`SELECT * FROM "${id}" LIMIT 5000`);
          nextTable.profile = nextProfile;
          const nextSnapshot = await loadSnapshot(id);
          setSnapshot(nextSnapshot);
          setLiveTest(null);
          setLiveForecast(null);
          log(`DuckDB-WASM loaded ${id}.parquet in browser`, "success");
        } else {
          const detail = await api.dataset(id);
          const profileData = (await api.profile(id)) as DatasetProfile;
          nextProfile = profileData;
          const outcome = await api.runDag(id, {
            nodes: [{ id: "source", op: "sql", kind: "clean", sql: "SELECT * FROM dataset LIMIT 5000" }],
            edges: [],
          });
          const value = outcome.values?.source as TableData | undefined;
          nextTable = value ?? {
            columns: (detail.preview?.columns ?? []) as string[],
            rows: (detail.preview?.rows ?? []) as Row[],
          };
          nextTable.profile = nextProfile;
          log(`FastAPI loaded ${id} and profiled ${nextProfile.rows} rows`, "success");
        }
        setTable(nextTable);
        setProfile(nextProfile);
        setNodes(defaultNodes(STATIC ? id : "dataset", nextTable.columns));
        nextProfile.warnings.forEach((warning) => log(warning, "warn"));
        const loaded = STATIC ? await loadSnapshot(id) : null;
        loaded?.model.leakage_warnings.forEach((warning) => log(warning, "warn"));
      } catch (error) {
        log((error as Error).message, "error");
      } finally {
        setBusy(false);
      }
    },
    [log],
  );

  useEffect(() => {
    if (STATIC) {
      setDatasets(DEMO_DATASETS.map((item) => ({ id: item.id, label: item.label })));
      void selectDataset(DEMO_DATASETS[0].id);
    } else {
      api
        .datasets()
        .then((payload) => {
          const items = payload.datasets
            .filter((item) =>
              ["ecommerce_orders", "credit_default", "saas_retention"].includes(String(item.id)),
            )
            .map((item) => ({ id: String(item.id), label: String(item.name) }));
          setDatasets(items);
          if (items[0]) void selectDataset(items[0].id);
        })
        .catch((error) => log((error as Error).message, "error"));
    }
  }, [selectDataset, log]);

  const executeFrom = useCallback(
    async (nodeId: string, editedSql?: string) => {
      const start = nodes.findIndex((node) => node.id === nodeId);
      if (start < 0) return;
      setBusy(true);
      try {
        if (!STATIC) {
          const payload = dagPayload(
            nodes.map((node) =>
              node.id === nodeId && editedSql !== undefined
                ? { ...node, code: editedSql, params: { ...node.params, sql: editedSql } }
                : node,
            ),
          );
          await streamRun({ dataset: selectedId, dag: payload, heal: true }, (event) => {
            const eventName = String(event.event ?? "");
            if (event.node) {
              setNodeStatus(String(event.node), {
                status: eventName === "done" ? "completed" : (eventName as DagNodeModel["status"]),
                cached: event.cached === true,
              });
            }
            if (event.error) log(String(event.error), "error");
          });
          const outcome = await api.runDag(selectedId, payload);
          const values = outcome.values as Record<string, TableData>;
          const lastSql = [...nodes].reverse().find((node) => node.op === "sql");
          if (lastSql && values[lastSql.id]) setTable({ ...values[lastSql.id], profile });
          log(`API recomputed ${nodes.length - start} node(s) from ${nodeId}`, "success");
          setNodes((items) => items.map((item) => ({ ...item, status: "completed" })));
          return;
        }

        let changed = false;
        for (let index = 0; index < nodes.length; index += 1) {
          const original = nodes[index];
          const code = index === start && editedSql !== undefined ? editedSql : original.code;
          const cachedEntry = cache.current.get(original.id);
          if (
            index < start ||
            (!changed &&
              cachedEntry?.code === code &&
              index !== start)
          ) {
            setNodeStatus(original.id, { status: "cached", cached: true });
            log(`${original.id} hit content cache`, "info");
            continue;
          }
          if (index === start) changed = true;
          setNodeStatus(original.id, { status: "running", cached: false });
          const startedAt = performance.now();
          if (original.op === "sql") {
            const check = isReadOnlySql(code);
            if (!check.allowed) {
              setNodeStatus(original.id, { status: "failed" });
              throw new Error(check.message ?? "SQL guardrail blocked statement");
            }
            const safeName = /^[A-Za-z_]\w*$/.test(original.id) ? original.id : `node_${index}`;
            await query(`CREATE OR REPLACE TABLE "${safeName}" AS ${code}`);
            const outcome = await query(`SELECT * FROM "${safeName}" LIMIT 5000`);
            cache.current.set(original.id, { code, table: outcome });
            const ms = Math.round(performance.now() - startedAt);
            setNodeStatus(original.id, {
              status: "completed",
              cached: false,
              rows: outcome.rows.length,
              ms,
              code,
              badges: badgesForSql(code),
            });
            setTable({ ...outcome, profile });
            log(`${original.id}: ${outcome.rows.length} rows in ${ms} ms`, "success");
          } else {
            setNodeStatus(original.id, { status: "completed", cached: false, ms: 0 });
            log(`${original.id}: Python snapshot-backed analysis`, "info");
          }
        }
      } catch (error) {
        log((error as Error).message, "error");
      } finally {
        setBusy(false);
      }
    },
    [nodes, selectedId, profile, setNodeStatus, log],
  );

  const runQuestion = useCallback(
    async (question: string) => {
      log(`Question: ${question}`, "info");
      if (!STATIC) {
        try {
          const outcome = await api.plan(selectedId, question);
          const planned = (outcome.plan?.nodes ?? []) as DagNodeModel[];
          setNodes(planned.map((node) => ({ ...node, status: "queued" })));
          const value = Object.values(outcome.result?.values ?? {})[0] as TableData | undefined;
          if (value) setTable({ ...value, profile });
          log(`Planned ${planned.length} node(s) with ${outcome.plan?.provider ?? "model"}`, "success");
        } catch (error) {
          log((error as Error).message, "error");
        }
        return;
      }
      const lowered = question.toLowerCase();
      if (lowered.includes("forecast") || lowered.includes("预测")) {
        setLiveForecast(snapshot?.forecast.result ?? null);
        log("Loaded real conformal forecast snapshot", "success");
        return;
      }
      if (lowered.includes("hypothesis") || lowered.includes("检验")) {
        const hypothesis = snapshot?.hypothesis as { result?: TestResultData } | undefined;
        if (hypothesis?.result?.name) {
          setLiveTest(hypothesis.result);
          log(`Loaded ${hypothesis.result.name} test result`, "success");
        }
        return;
      }
      if (lowered.includes("shap") || lowered.includes("解释")) {
        log(`SHAP top feature: ${snapshot?.model.global_importance[0]?.feature ?? "unavailable"}`, "success");
        return;
      }
      const group = firstStringColumn(table);
      const numeric = firstNumericColumn(table);
      const source = STATIC ? selectedId : "dataset";
      const sql = `SELECT "${group}", count(*) AS rows, avg(CAST("${numeric}" AS DOUBLE)) AS avg_value FROM "${source}" GROUP BY "${group}" ORDER BY rows DESC`;
      setNodes((items) =>
        items.map((item) =>
          item.id === "aggregate" ? { ...item, code: sql, badges: badgesForSql(sql) } : item,
        ),
      );
      await executeFrom("aggregate", sql);
    },
    [log, selectedId, snapshot, table, executeFrom, profile],
  );

  const exportReport = useCallback(
    async (format: "py" | "ipynb" | "html") => {
      const statements = nodes.filter((node) => node.op === "sql").map((node) => node.code);
      if (!STATIC) {
        try {
          const response = await fetch("/api/export", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: "Gridloom report", statements, format }),
          });
          if (!response.ok) throw new Error(`Export failed: ${response.status}`);
          downloadText(`gridloom-report.${format}`, await response.text(), "text/plain");
          log(`Exported ${format} from API`, "success");
        } catch (error) {
          log((error as Error).message, "error");
        }
        return;
      }
      const title = "Gridloom offline report";
      if (format === "py")
        downloadText("gridloom-report.py", exportPython(title, statements, audit), "text/x-python");
      if (format === "ipynb")
        downloadText("gridloom-report.ipynb", exportNotebook(title, statements, audit), "application/json");
      if (format === "html")
        downloadText("gridloom-report.html", exportHtml(title, statements, audit, nodes), "text/html");
      log(`Exported standalone ${format} in browser`, "success");
    },
    [nodes, audit, log],
  );

  const onUpload = useCallback(
    async (file: File) => {
      try {
        const name = await registerUpload(file.name, await file.arrayBuffer());
        const nextProfile = await profileTable(name);
        const outcome = await query(`SELECT * FROM "${name}" LIMIT 5000`);
        outcome.profile = nextProfile;
        setProfile(nextProfile);
        setTable(outcome);
        setNodes(defaultNodes(name, outcome.columns));
        setSelectedId(name);
        setSnapshot(null);
        log(`Loaded ${file.name} into DuckDB-WASM (${nextProfile.rows} rows)`, "success");
      } catch (error) {
        log((error as Error).message, "error");
      }
    },
    [log],
  );

  const presets = useMemo(
    () => ["Revenue by group", "Run hypothesis test", "Show conformal forecast", "Explain with SHAP"],
    [],
  );
  const selectedDataset = DEMO_DATASETS.find((item) => item.id === selectedId);
  const digest = selectedId ? manifest.files[`${selectedId}.json`]?.sha256 ?? "" : "";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">Gridloom</span>
        </div>
        <div className="topbar-meta">
          <span className="mode-chip">{STATIC ? "Static WASM" : "Local API"}</span>
          <span className="mono muted">{STATIC ? `engine ${manifest.engine_version}` : "port 8000"}</span>
          <button className="provenance" onClick={() => setShowProvenance(true)}>
            <Icon name="shield" size={14} /> Real Engine Snapshot · SHA-256 · Reproduce via CLI
          </button>
        </div>
      </header>

      <div className="workspace">
        <aside className="rail">
          <div className="rail-section">
            <div className="rail-label">Datasets</div>
            {datasets.map((dataset) => (
              <button
                className={`rail-item ${dataset.id === selectedId ? "active" : ""}`}
                key={dataset.id}
                onClick={() => void selectDataset(dataset.id)}
              >
                <span>{dataset.label}</span>
                <span className="mono muted">
                  {STATIC ? manifest.parquet_files[dataset.id]?.rows ?? "" : ""}
                </span>
              </button>
            ))}
          </div>
          <div className="rail-section">
            <div className="rail-label">Engine audit</div>
            <div className="rail-note">
              <span className="status-dot completed" />
              {profile.rows.toLocaleString()} rows profiled
            </div>
            <div className="rail-warnings">
              {profile.warnings.slice(0, 4).map((warning) => (
                <span className="badge badge-warn" key={warning}>
                  {warning.split(":")[0]}
                </span>
              ))}
            </div>
          </div>
          {selectedDataset && (
            <div className="rail-section provenance-card">
              <div className="rail-label">Source</div>
              <div className="mono tiny">{selectedDataset.description}</div>
              <div className="mono tiny muted">{digest.slice(0, 16)}…</div>
            </div>
          )}
        </aside>

        <main className="main-grid">
          <DataGrid table={table} onFile={onUpload} />
          <PipelineCanvas
            nodes={nodes}
            edges={[
              { source: "source", target: "aggregate" },
              { source: "aggregate", target: "hypothesis" },
              { source: "hypothesis", target: "forecast" },
              { source: "forecast", target: "model" },
            ]}
            selectedId={selectedNode}
            onSelect={setSelectedNode}
            onRunSql={(id, sql) => void executeFrom(id, sql)}
          />
          <ChartPanel snapshot={snapshot} liveTest={liveTest} liveForecast={liveForecast} />
        </main>
      </div>

      <ChatCommandBar
        onRun={(question) => void runQuestion(question)}
        onExport={(format) => void exportReport(format)}
        audit={audit}
        presets={presets}
        busy={busy}
      />

      {showProvenance && (
        <div className="modal-backdrop" onClick={() => setShowProvenance(false)}>
          <div className="modal" onClick={(event) => event.stopPropagation()}>
            <h2>Reproducible snapshot</h2>
            <p className="muted">
              Python engine version and exact reproduction command for the displayed statistics.
            </p>
            <dl>
              <dt>Engine</dt>
              <dd className="mono">{manifest.engine_version}</dd>
              <dt>SHA-256</dt>
              <dd className="mono break">
                {digest || manifest.files["ecommerce_orders.json"].sha256}
              </dd>
              <dt>Command</dt>
              <dd className="mono">{manifest.reproduce_command}</dd>
              <dt>Coverage</dt>
              <dd className="mono">target {manifest.target_coverage.toFixed(2)}</dd>
            </dl>
            <button className="button primary" onClick={() => setShowProvenance(false)}>
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
