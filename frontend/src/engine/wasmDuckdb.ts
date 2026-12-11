/* Stub used by the API-mode build; DuckDB-WASM is excluded from frontend/dist. */

import type { AsyncDuckDBConnection } from "@duckdb/duckdb-wasm";
import type { DatasetProfile, TableData } from "../types";

const message = "DuckDB-WASM is only available in the static demo build";

export async function initEngine(): Promise<AsyncDuckDBConnection> {
  throw new Error(message);
}
export async function query(_sql: string): Promise<TableData> {
  throw new Error(message);
}
export async function loadParquet(_name: string, _url: string): Promise<void> {
  throw new Error(message);
}
export async function registerUpload(_filename: string, _payload: ArrayBuffer): Promise<string> {
  throw new Error(message);
}
export async function profileTable(_name: string): Promise<DatasetProfile> {
  throw new Error(message);
}
export function isReadOnlySql(_sql: string): { allowed: boolean; message?: string } {
  return { allowed: false, message };
}
