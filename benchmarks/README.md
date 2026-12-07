# Gridloom benchmarks

This directory hosts deterministic, reproducible evaluation tasks for tabular
analysis. Phase 0 provides three seeded dirty datasets and the grading
primitives; the multi-model runner lands in Phase 5.

## Datasets

| file | structure | seeded dirt |
| --- | --- | --- |
| `ecommerce_orders.csv` | orders, customers, regions, channels | missing quantities, casing drift, price outliers, duplicate rows |
| `credit_default.csv` | applicant credit profiles | missing income, inconsistent education labels, class imbalance |
| `saas_retention.csv` | cohort × activity month | missing seats, casing drift, repeated account ids |

Regenerate them with:

```bash
python benchmarks/datasets/generate.py --out benchmarks/datasets
```

## Commands

```bash
python benchmarks/run_benchmark.py --list
python benchmarks/run_benchmark.py --self-check
```

Both commands print real computed values (SHA-256 digests and guardrail
decisions). No result numbers are hardcoded.
