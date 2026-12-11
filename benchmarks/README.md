# Gridloom benchmarks

Deterministic, reproducible evaluation for tabular analysis. No network access
is required and no external model score is fabricated.

## 1,000-task suite

```bash
uv run python benchmarks/datasets/generate_tasks.py --count 1000
uv run gridloom bench --mode offline
uv run gridloom bench --mode offline --limit 100
uv run gridloom bench --mode llm --models openai:gpt-4o-mini --resume
```

Categories: SQL cleaning/aggregation, four SQL guardrails (Join inflation,
Simpson paradox, survivor bias, small groups), automatic hypothesis testing,
leakage + TreeSHAP signal recovery, conformal forecasting and data profiling.

Offline results are written to `benchmarks/results/results.json` and
`summary.md`. LLM mode writes append-only `llm_runs.jsonl` records and a
Hugging Face Datasets-compatible `llm_dataset.jsonl`, with resume by
`(task_id, model)`.

## Datasets

| file | rows | seeded dirt |
| --- | ---: | --- |
| `ecommerce_orders.csv` | 4,100 | missing quantities, casing drift, price outliers, duplicate rows, post-outcome `status` |
| `credit_default.csv` | 4,000 | missing income, inconsistent education labels, class imbalance |
| `saas_retention.csv` | 4,000 | missing seats, casing drift, repeated account ids |

Regenerate:

```bash
uv run python benchmarks/datasets/generate.py --out benchmarks/datasets
```

## Integrity

```bash
uv run python benchmarks/run_benchmark.py --list
uv run python benchmarks/run_benchmark.py --self-check
```

Both commands print computed SHA-256 digests and guardrail decisions. Offline
summaries label unexecuted external models `Not executed (offline mode)`.
