# ADR-004: Reproducible benchmarks and split-asset release packaging

## Status

Accepted (Phase 5).

## Context

Gridloom needs a release that can be evaluated, not just demoed. Three
constraints drove the final packaging:

1. Cloudflare Pages rejects any single file above 25 MiB. A single DuckDB-WASM
   binary is 34,242,586 bytes.
2. The Python wheel must stay lightweight and must not carry the browser-only
   WASM payload.
3. Benchmark claims must be reproducible offline, and external LLM scores must
   never be invented.

## Decisions

### Browser demo assets

- Split `duckdb-eh.wasm` into 12 MiB same-origin parts at build time.
- The browser fetches the parts, concatenates them in memory and passes a
  `Blob` URL to `AsyncDuckDB.instantiate`.
- Only the EH variant is shipped; MVP/COI variants are excluded.
- Demo-only assets live in `frontend/public-demo/` and are emitted by a Vite
  plugin only for `--mode demo`, so `frontend/dist` contains no WASM or parquet.

### JavaScript size

- ECharts is registered from `echarts/core` with only line, bar and scatter
  charts plus grid, tooltip and canvas renderer.
- React, ECharts, React Flow and TanStack Table are split into separate chunks.
- Large snapshots are fetched from `public-demo/demo/snapshots/` on dataset
  switch and are not imported into the main bundle.

### Wheel packaging

- `npm run build` produces the API-mode SPA without WASM.
- That output is copied to `gridloom/web_dist/` and included in the wheel.
- The server resolves the static directory in this order:
  `GRIDLOOM_STATIC_DIR`, packaged `web_dist/`, then source-tree `frontend/dist/`.

### Benchmarks

- The generator produces 1,000 deterministic tasks from a fixed seed.
- Offline execution uses the real engine and writes `results.json` and
  `summary.md`.
- LLM mode writes append-only JSONL and supports `--resume` by skipping completed
  `(task_id, model)` pairs.
- Offline summaries label external models `Not executed (offline mode)`; no
  placeholder score is written.

## Consequences

- Static demo total payload remains well above 25 MiB in aggregate, but the
  largest individual file is 12 MiB, satisfying the Pages limit.
- The wheel is roughly 1 MB (plus dependencies) and does not contain WASM.
- Benchmark scores are slower to produce than a static table, but every number
  is traceable to an execution log.
