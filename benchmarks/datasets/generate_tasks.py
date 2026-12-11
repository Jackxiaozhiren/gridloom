"""Deterministic generator for 1,000+ dirty-table analysis tasks.

Every task carries a real payload and deterministic ground truth. No network
access and no fabricated model scores are involved.
"""

from __future__ import annotations

import argparse
import json
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

SEED = 20261211
CATEGORIES = (
    "sql_aggregate",
    "sql_clean",
    "guardrail_join",
    "guardrail_simpson",
    "guardrail_survivor",
    "guardrail_small",
    "hypothesis",
    "leakage_shap",
    "forecast",
    "profiling",
)
TASK_PATH = Path(__file__).parent / "tasks.jsonl"


def _sql_aggregate(rng: random.Random, index: int) -> dict[str, Any]:
    rows = []
    totals: dict[str, int] = {}
    for row_id in range(24):
        region = ("North", "South", "East")[row_id % 3]
        amount = rng.randint(5, 90)
        rows.append({"region": region, "amount": amount})
        totals[region] = totals.get(region, 0) + amount
    return {
        "prompt": "Aggregate revenue by region",
        "payload": {
            "rows": rows,
            "sql": "SELECT region, sum(amount) AS total FROM data GROUP BY region ORDER BY region",
        },
        "expected": {
            "rows": [{"region": key, "total": value} for key, value in sorted(totals.items())]
        },
    }


def _sql_clean(rng: random.Random, index: int) -> dict[str, Any]:
    rows = []
    expected: set[tuple[str, int]] = set()
    for _ in range(28):
        region = ("North", "South", "East")[rng.randrange(3)]
        amount = rng.randint(5, 90)
        rows.append({"region": region, "amount": amount})
        expected.add((region, amount))
    rows.extend(rows[:4])
    rows.extend([{"region": "North", "amount": None}, {"region": "", "amount": None}])
    return {
        "prompt": "Remove duplicates and null amounts",
        "payload": {
            "rows": rows,
            "sql": (
                "SELECT DISTINCT region, amount FROM data "
                "WHERE amount IS NOT NULL AND region <> '' ORDER BY region, amount"
            ),
        },
        "expected": {
            "rows": [{"region": region, "amount": amount} for region, amount in sorted(expected)]
        },
    }


def _guardrail_join(rng: random.Random, index: int) -> dict[str, Any]:
    before = 60 + index
    ratio = 3 if index % 2 == 0 else 1
    return {
        "prompt": "Join orders to a fan-out table",
        "payload": {
            "sql": "SELECT * FROM orders o JOIN events e ON o.id = e.order_id",
            "rows_before": before,
            "rows_after": before * ratio,
        },
        "expected": {"warning": ratio > 2, "allowed": True},
    }


def _guardrail_simpson(index: int) -> dict[str, Any]:
    overall = 0.6
    groups = {"alpha": -0.2, "beta": -0.35} if index % 2 == 0 else {"alpha": 0.4, "beta": -0.1}
    return {
        "prompt": "Check Simpson paradox before reporting",
        "payload": {"overall_effect": overall, "group_effects": groups},
        "expected": {"warning": index % 2 == 0},
    }


def _guardrail_survivor(index: int) -> dict[str, Any]:
    before = 200
    after = 150 if index % 2 == 0 else 190
    return {
        "prompt": "Check whether filtering dropped too many rows",
        "payload": {"rows_before": before, "rows_after": after},
        "expected": {"warning": after / before < 0.8},
    }


def _guardrail_small(index: int) -> dict[str, Any]:
    sizes = [8, 40] if index % 2 == 0 else [48, 55]
    return {
        "prompt": "Check group sample sizes",
        "payload": {"group_sizes": sizes},
        "expected": {"warning": min(sizes) < 30},
    }


def _hypothesis(rng: random.Random, index: int) -> dict[str, Any]:
    shift = 0.0 if index % 2 == 0 else 0.9
    left = [rng.gauss(0, 1) for _ in range(40)]
    right = [rng.gauss(shift, 1) for _ in range(40)]
    return {
        "prompt": "Test whether the two groups differ",
        "payload": {"left": left, "right": right, "alpha": 0.05},
        "expected": {"significant": index % 2 == 1},
    }


def _leakage_shap(rng: random.Random, index: int) -> dict[str, Any]:
    rows: dict[str, list[Any]] = {
        "customer_id": [],
        "signal": [],
        "noise_a": [],
        "noise_b": [],
        "target": [],
    }
    for row_index in range(80):
        signal = rng.gauss(0, 1)
        noise_a = rng.gauss(0, 1)
        noise_b = rng.gauss(0, 1)
        rows["customer_id"].append(f"C{row_index:04d}")
        rows["signal"].append(signal)
        rows["noise_a"].append(noise_a)
        rows["noise_b"].append(noise_b)
        rows["target"].append(1 if signal * 2 + noise_a * 0.1 > 0 else 0)
    return {
        "prompt": "Fit LightGBM and identify the true signal with TreeSHAP",
        "payload": {"rows": rows},
        "expected": {"top_feature": "signal", "leakage_warning": True},
    }


def _forecast(rng: random.Random, index: int) -> dict[str, Any]:
    series = []
    for step in range(120):
        series.append(
            10
            + 0.03 * step
            + 4 * __import__("math").sin(2 * __import__("math").pi * step / 12)
            + rng.gauss(0, 0.5)
        )
    return {
        "prompt": "Forecast the next window with conformal intervals",
        "payload": {"series": series, "season_length": 12, "coverage": 0.9},
        "expected": {"min_coverage": 0.8},
    }


def _profiling(rng: random.Random, index: int) -> dict[str, Any]:
    values: dict[str, list[Any]] = {
        "row_id": [f"R{row:04d}" for row in range(60)],
        "region": [("North", "South", "East")[row % 3] for row in range(60)],
        "amount": [None if row % 4 == 0 else rng.gauss(40, 8) for row in range(60)],
    }
    values["amount"][-1] = 9999.0
    return {
        "prompt": "Profile missing values, identifiers and outliers",
        "payload": {"rows": values},
        "expected": {"warnings": ["missing", "identifier"]},
    }


BUILDERS: dict[str, Callable[..., dict[str, Any]]] = {
    "sql_aggregate": _sql_aggregate,
    "sql_clean": _sql_clean,
    "guardrail_join": _guardrail_join,
    "guardrail_simpson": _guardrail_simpson,
    "guardrail_survivor": _guardrail_survivor,
    "guardrail_small": _guardrail_small,
    "hypothesis": _hypothesis,
    "leakage_shap": _leakage_shap,
    "forecast": _forecast,
    "profiling": _profiling,
}


def generate_tasks(count: int = 1000, seed: int = SEED) -> list[dict[str, Any]]:
    if count < 1:
        raise ValueError("count must be positive")
    tasks: list[dict[str, Any]] = []
    for index in range(count):
        category = CATEGORIES[index % len(CATEGORIES)]
        builder = BUILDERS[category]
        rng = random.Random(seed + index * 97)
        task = (
            builder(rng, index)
            if category
            in {
                "sql_aggregate",
                "sql_clean",
                "guardrail_join",
                "hypothesis",
                "leakage_shap",
                "forecast",
                "profiling",
            }
            else builder(index)
        )
        tasks.append(
            {
                "id": f"{category}-{index // len(CATEGORIES) + 1:04d}",
                "category": category,
                **task,
            }
        )
    return tasks


def write_tasks(path: Path = TASK_PATH, count: int = 1000, seed: int = SEED) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for task in generate_tasks(count, seed):
            handle.write(json.dumps(task, ensure_ascii=False, sort_keys=True) + "\n")
    return path


def load_tasks(path: Path = TASK_PATH, limit: int | None = None) -> list[dict[str, Any]]:
    if not path.exists():
        write_tasks(path)
    tasks = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return tasks[:limit] if limit else tasks


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic benchmark tasks")
    parser.add_argument("--out", type=Path, default=TASK_PATH)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    path = write_tasks(args.out, args.count, args.seed)
    print(f"wrote {args.count} tasks to {path}")


if __name__ == "__main__":
    main()
