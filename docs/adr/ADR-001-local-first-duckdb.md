# ADR-001: Local-first DuckDB as the single data engine

- Status: Accepted
- Date: 2026-12-06

## Context

An AI analysis workbench must work offline, avoid hosted databases, and give
identical answers in the Python package, the CLI, the API server, and the
browser demo. Managed data services would add cost, credentials, and a network
failure mode that conflicts with the local-first product goal.

## Decision

Use DuckDB in-process (`duckdb` in Python, `@duckdb/duckdb-wasm` in the browser)
as the canonical SQL engine. Files stay on the user's disk or in the browser
sandbox. Parquet and CSV are the interchange formats for snapshots.

## Consequences

- No database server, credentials, or paid resource is required.
- The same SQL dialect is available server-side and in the static demo.
- Very large datasets are bounded by local memory; the web grid virtualises
  rows and the API caps previews.
