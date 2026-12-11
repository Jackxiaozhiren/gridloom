/* Local-only DuckDB-WASM engine. WASM is fetched as same-origin parts and assembled in memory. */

import { AsyncDuckDB, ConsoleLogger, type AsyncDuckDBConnection } from "@duckdb/duckdb-wasm";
import workerUrl from "@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js?url";
import type { ColumnStats, DatasetProfile, Row, TableData } from "../types";

let connection: AsyncDuckDBConnection | null = null;
let database: AsyncDuckDB | null = null;

interface WasmManifest {
  total_bytes: number;
  sha256: string;
  parts: Array<{ name: string; bytes: number; sha256: string }>;
}

async function wasmBlobUrl(): Promise<string> {
  const base = `${import.meta.env.BASE_URL}demo/wasm/`;
  const manifest = (await (await fetch(`${base}manifest.json`)).json()) as WasmManifest;
  const buffers = await Promise.all(
    manifest.parts.map(async (part) => {
      const response = await fetch(`${base}${part.name}`);
      if (!response.ok) throw new Error(`failed to fetch WASM part ${part.name}`);
      return new Uint8Array(await response.arrayBuffer());
    }),
  );
  const merged = new Uint8Array(manifest.total_bytes);
  let offset = 0;
  buffers.forEach((buffer) => {
    merged.set(buffer, offset);
    offset += buffer.length;
  });
  return URL.createObjectURL(new Blob([merged], { type: "application/wasm" }));
}

export async function initEngine(): Promise<AsyncDuckDBConnection> {
  if (connection) return connection;
  const worker = new Worker(workerUrl, { type: "module" });
  const db = new AsyncDuckDB(new ConsoleLogger(), worker);
  await db.instantiate(await wasmBlobUrl());
  database = db;
  connection = await db.connect();
  return connection;
}

function toRows(table: {
  numRows: number;
  schema: { fields: Array<{ name: string }> };
  getChildAt(index: number): { get(index: number): unknown } | null;
}): Row[] {
  const names = table.schema.fields.map((field) => field.name);
  const rows: Row[] = [];
  for (let index = 0; index < table.numRows; index += 1) {
    const row: Row = {};
    names.forEach((name, column) => {
      const value = table.getChildAt(column)?.get(index);
      row[name] = value === undefined ? null : (value as Row[string]);
    });
    rows.push(row);
  }
  return rows;
}

export async function query(sql: string): Promise<TableData> {
  const conn = await initEngine();
  const started = performance.now();
  const arrow = await conn.query(sql);
  return {
    columns: arrow.schema.fields.map((field) => field.name),
    rows: toRows(arrow),
    source: `duckdb-wasm · ${Math.round(performance.now() - started)} ms`,
  };
}

export async function loadParquet(name: string, url: string): Promise<void> {
  const conn = await initEngine();
  const response = await fetch(url);
  if (!response.ok) throw new Error(`failed to load ${url}`);
  const buffer = new Uint8Array(await response.arrayBuffer());
  await database?.registerFileBuffer(`${name}.parquet`, buffer);
  await conn.query(`CREATE OR REPLACE TABLE "${name}" AS SELECT * FROM read_parquet('${name}.parquet')`);
}

export async function registerUpload(filename: string, payload: ArrayBuffer): Promise<string> {
  const conn = await initEngine();
  const safe = filename.replace(/[^A-Za-z0-9_.-]/g, "_").slice(0, 60) || "upload";
  await database?.registerFileBuffer(safe, new Uint8Array(payload));
  const lower = safe.toLowerCase();
  if (lower.endsWith(".parquet")) {
    await conn.query(`CREATE OR REPLACE TABLE upload AS SELECT * FROM read_parquet('${safe}')`);
  } else if (lower.endsWith(".csv") || lower.endsWith(".tsv")) {
    const delim = lower.endsWith(".tsv") ? "\\t" : ",";
    await conn.query(
      `CREATE OR REPLACE TABLE upload AS SELECT * FROM read_csv_auto('${safe}', header=true, delim='${delim}')`,
    );
  } else {
    throw new Error("only CSV and Parquet uploads are supported");
  }
  return "upload";
}

function numericRatio(values: number[]): number {
  if (values.length < 4) return 0;
  const sorted = [...values].sort((a, b) => a - b);
  const quantile = (p: number) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))];
  const q1 = quantile(0.25);
  const q3 = quantile(0.75);
  const iqr = q3 - q1;
  if (!iqr) return 0;
  return values.filter((value) => value < q1 - 1.5 * iqr || value > q3 + 1.5 * iqr).length / values.length;
}

export async function profileTable(name: string): Promise<DatasetProfile> {
  const conn = await initEngine();
  const total = Number((await conn.query(`SELECT count(*) AS n FROM "${name}"`)).getChildAt(0)?.get(0) ?? 0);
  const description = toRows(await conn.query(`DESCRIBE "${name}"`));
  const columns: ColumnStats[] = [];
  const warnings: string[] = [];
  for (const row of description) {
    const columnName = String(row.column_name);
    const dtype = String(row.column_type);
    const stats = toRows(
      await conn.query(
        `SELECT count(*) - count("${columnName}") AS nulls, count(DISTINCT "${columnName}") AS distincts FROM "${name}"`,
      ),
    )[0];
    const nullCount = Number(stats?.nulls ?? 0);
    const distinct = Number(stats?.distincts ?? 0);
    const missing = total ? nullCount / total : 0;
    const out: ColumnStats = {
      name: columnName,
      dtype,
      null_count: nullCount,
      distinct_count: distinct,
      missing_ratio: missing,
      unique_ratio: total ? distinct / total : 0,
      iqr_outlier_ratio: null,
      warnings: [],
    };
    if (/INT|FLOAT|DOUBLE|DECIMAL/.test(dtype)) {
      const values = toRows(
        await conn.query(`SELECT CAST("${columnName}" AS DOUBLE) AS v FROM "${name}" WHERE "${columnName}" IS NOT NULL LIMIT 5000`),
      ).map((item) => Number(item.v)).filter((value) => Number.isFinite(value));
      out.iqr_outlier_ratio = numericRatio(values);
    }
    if (missing > 0.2) {
      const warning = `${columnName}: ${(missing * 100).toFixed(1)}% missing values`;
      out.warnings?.push(warning);
      warnings.push(warning);
    }
    if (total > 20 && distinct === total && /(TEXT|VARCHAR)/.test(dtype)) {
      const warning = `${columnName}: near-unique key, likely identifier`;
      out.warnings?.push(warning);
      warnings.push(warning);
    }
    columns.push(out);
  }
  return { rows: total, columns, warnings };
}

export function isReadOnlySql(sql: string): { allowed: boolean; message?: string } {
  const normalized = sql.trim().toUpperCase();
  if (!normalized.startsWith("SELECT") && !normalized.startsWith("WITH")) {
    return { allowed: false, message: "only SELECT statements run in the browser sandbox" };
  }
  if (/\b(DROP|DELETE|UPDATE|INSERT|CREATE|ALTER|COPY|ATTACH|TRUNCATE)\b/.test(normalized)) {
    return { allowed: false, message: "write operations are blocked by the SQL guardrail" };
  }
  return { allowed: true };
}
