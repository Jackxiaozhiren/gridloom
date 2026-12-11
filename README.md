# Gridloom

Gridloom is an open-source, local-first AI workbench for tabular analysis and
predictive modeling. Every analysis is an editable DAG; every statistic is
computed by a real algorithm; every result can be exported and reproduced.

**[Live zero-backend demo](https://gridloom-demo.pages.dev)** · data stays in the
browser via DuckDB-WASM. **Local mode** runs the full Python engine behind
FastAPI and a WebSocket status stream.

## Why Gridloom

| | Gridloom | Black-box chat analysis | Cloud notebook |
| --- | --- | --- | --- |
| Data location | Local machine / browser | Vendor servers | Vendor cloud |
| Method visibility | Editable DAG + audit log | Hidden prompt | Code, but no guardrails |
| Statistical rigor | Assumption checks, BH-FDR, conformal intervals, TreeSHAP | Varies, often unverifiable | Depends on author |
| Offline use | Full deterministic engine | Usually no | Usually no |
| Cost | Zero required API spend | Subscription | Compute + storage |
| Reproducibility | CLI + SHA-256 snapshots | Chat transcript | Notebook state |

Gridloom is not a chat wrapper around a database. A language model may only
propose a validated DAG or a bounded repair patch; it never reads data directly,
and the deterministic engine remains fully usable with no model at all.

## 60-second start

```bash
python -m venv .venv && source .venv/bin/activate
pip install gridloom
gridloom serve
# open http://127.0.0.1:8000
```

The wheel ships the lightweight React workbench and three bundled dirty datasets.
No Node.js, no external database, no API key.

Run a first analysis and export a standalone report:

```bash
gridloom run examples/revenue_by_region.json --report html --output report.html
```

Use a model only if you want one:

```bash
GRIDLOOM_LLM_PROVIDER=ollama GRIDLOOM_LLM_MODEL=llama3.1 gridloom serve
GRIDLOOM_LLM_PROVIDER=openai GRIDLOOM_API_KEY=... gridloom serve
```

Supported providers: `ollama`, `openai`, `anthropic`, `gemini`, `compatible`,
plus the default deterministic `none` mode.

## What is in the workbench

- **Virtualized data grid** with type labels, missing rates, histograms, outlier
  highlighting, high-cardinality ID and leakage badges.
- **Editable SQL DAG** with four atomic node types (`sql`, `hypothesis`,
  `forecast`, `model`), content-hash caching and true downstream recomputation.
- **Guardrails** for Join row inflation, Simpson's paradox, survivor bias and
  small group sizes.
- **Statistics** with automatic test selection, effect sizes, 95% intervals and
  Benjamini-Hochberg FDR.
- **Forecasting** with a strict Train → Calibration → Test split and split
  conformal intervals.
- **Modeling** with LightGBM cross-validation and TreeSHAP global, beeswarm and
  waterfall data.
- **Exports** to standalone `.py`, `.ipynb` and zero-CDN `.html`.

## Architecture

```
local files ──> DuckDB ──> core/ (immutable DAG · SQL guardrail · sandbox · export)
                   │                │
                   │                ├──> stats/ (tests · conformal forecast · SHAP)
                   │                └──> agent/ (LLM proposes DAG only)
                   │
              FastAPI + WebSocket ──> frontend/ React workbench
                   │
                   └──> static mode: DuckDB-WASM + split WASM chunks + real snapshots
```

Design decisions: [`docs/adr/`](docs/adr).

## Benchmarks

The suite generates **1,000 deterministic tasks** across cleaning/aggregation,
four SQL guardrails, hypothesis testing, leakage + TreeSHAP, conformal forecasting
and profiling.

```bash
# zero-LLM deterministic baseline
uv run gridloom bench --mode offline --output benchmarks/results

# faster layered run
uv run gridloom bench --mode offline --limit 100

# multi-model batch evaluation, append-only JSONL with resume
uv run gridloom bench --mode llm --models openai:gpt-4o-mini --resume
```

Offline mode never fabricates external model scores: unexecuted models are
recorded as `Not executed (offline mode)`. LLM mode writes one record per
task/model immediately and exports a Hugging Face Datasets-compatible JSONL.

## Development

```bash
uv venv .venv && uv sync --extra dev
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src
uv run pytest --cov=gridloom --cov-report=term-missing

cd frontend
npm install
npm run dev                 # http://localhost:5173, proxies /api
npm run build               # lightweight SPA, no DuckDB-WASM
npm run build:demo          # static demo, split WASM + parquet snapshots
npm run check:pages         # enforces Cloudflare Pages 25 MiB single-file limit
npm run e2e
```

Static demo assets are generated from the Python engine:

```bash
uv run python scripts/build_demo_snapshots.py
```

This writes real profiles, hypothesis tests, conformal forecast points and
TreeSHAP data, plus `manifest.json` with SHA-256, engine version, target coverage
and the exact reproduction command.

## Layout

```
src/gridloom/core/      DuckDB data engine, immutable DAG, SQL guardrail, sandbox, export
src/gridloom/stats/     profiler, hypothesis tests, conformal forecasting, LightGBM + SHAP
src/gridloom/agent/     provider-neutral httpx clients, strict planner, bounded self-healer
src/gridloom/server/    FastAPI REST + WebSocket service
src/gridloom/web_dist/  lightweight SPA bundled into the wheel
frontend/               React + TypeScript workbench and static demo
benchmarks/             1,000-task generator, graders and offline/LLM runners
docs/adr/               architecture decision records
```

## License

MIT
