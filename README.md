# Gridloom

Gridloom is an open-source, local-first AI workbench for tabular analysis and
predictive modeling. It is a free, self-hosted alternative to hosted analysis
assistants: DuckDB runs locally (or in the browser via DuckDB-WASM), every
analysis is a visible and editable DAG, and statistical results are computed by
real algorithms rather than produced by a language model.

- **Zero paid resources** — no managed database, no required API key, no hosted
  dependency. Ollama, BYOK OpenAI/Anthropic/Gemini-compatible endpoints, and a
  deterministic zero-LLM mode are all first-class.
- **Transparent analysis** — natural-language requests become validated,
  editable DAG nodes; results can be exported as Python, notebooks and reports.
- **Statistical depth** — assumption-checked hypothesis tests, forward-chained
  forecasting with conformal intervals, and LightGBM + TreeSHAP explanations.
- **Library first** — the Python core imports and runs without FastAPI or React.

> Implementation status: **Phase 3 (LLM agent, self-healing DAG, REST/WebSocket)**.
> The deterministic core remains available without a model; zero-LLM mode proposes
> rule-based DAGs offline. Later phases add the interactive React workbench and
> DuckDB-WASM static demo.

## 60-second start

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"

gridloom config
gridloom run examples/revenue_by_region.json --stats
gridloom serve                      # http://127.0.0.1:8000, docs at /docs
```

Web client:

```bash
cd frontend
npm install
npm run dev                         # http://localhost:5173, proxies /api
```

Static, zero-backend demo build:

```bash
cd frontend
npm run build:demo                  # outputs frontend/dist-demo
```

The Cloudflare Pages project is `gridloom-demo`
(`https://gridloom-demo.pages.dev`); the deploy workflow builds
`VITE_DEMO_MODE=static` automatically.

## Architecture

```
local files ──> DuckDB (Python) ──> core/ (DAG · guardrail · sandbox · export)
                     │                      │
                     │                      ├──> stats/ (tests · forecast · SHAP)
                     │                      └──> agent/ (LLM proposes DAG only)
                     │
                 FastAPI + WebSocket ──> frontend/ (React + TS)
                     │
                     └────────> zero-backend mode: DuckDB-WASM in the browser
```

Design decisions are recorded in `docs/adr/ADR-001..003.md`.

## Quality gates

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy --strict src
uv run pytest --cov=gridloom --cov-report=term-missing

cd frontend
npx tsc --noEmit
npm run lint
npm test
npm run build
npm run e2e
```

The same commands run in `.github/workflows/ci.yml`. Datasets and benchmark
self-checks are reproducible:

```bash
python benchmarks/datasets/generate.py --out benchmarks/datasets
python benchmarks/run_benchmark.py --list
python benchmarks/run_benchmark.py --self-check
```

## Configuration

Backend configuration uses only `GRIDLOOM_*` variables; see `.env.example`.

| variable | default | purpose |
| --- | --- | --- |
| `GRIDLOOM_HOST` | `127.0.0.1` | API bind address |
| `GRIDLOOM_PORT` | `8000` | API port |
| `GRIDLOOM_DATA_DIR` | `data` | local datasets |
| `GRIDLOOM_LLM_PROVIDER` | `none` | `none`, `ollama`, `openai`, `compatible` |
| `GRIDLOOM_LLM_MODEL` | `gpt-4o-mini` | model id |
| `GRIDLOOM_API_KEY` | — | BYOK for hosted providers |
| `GRIDLOOM_OLLAMA_HOST` | `http://127.0.0.1:11434` | local Ollama |
| `GRIDLOOM_LLM_BASE_URL` | — | compatible gateway base URL |

## Layout

```
src/gridloom/
  core/       DuckLake, immutable DAG, SQL guardrail, sandbox, exporter
  stats/      profiler, hypothesis selection, forecasting, modeling
  agent/      LLM boundary, strict planner, bounded self-healer
  server/     FastAPI app and schemas
  engine/     deterministic spec interpreter (Phase 0 baseline)
frontend/     React + TypeScript workbench and DuckDB-WASM demo
benchmarks/   seeded dirty datasets and deterministic graders
tests/        unit, integration, statistical, naming-contract suites
docs/adr/     architecture decision records
```

## License

MIT
