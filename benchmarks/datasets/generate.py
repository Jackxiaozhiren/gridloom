"""Deterministic generators for three realistically dirty benchmark tables.

The generated values are synthetic inputs, not fabricated results: every CSV is
reproducible from its seed and every downstream metric is computed by real
algorithms. Run `python benchmarks/datasets/generate.py --out benchmarks/datasets`.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

SEED = 20261206
REGIONS = ("North", "South", "East", "West")
CHANNELS = ("Direct", "Partner", "Online")
PRODUCTS = ("Loom Pro", "Loom Lite", "Thread Kit", "Warp Pack")


def _maybe_missing(rng: random.Random, value: Any, rate: float = 0.05) -> Any:
    return "" if rng.random() < rate else value


def _ecommerce(rng: random.Random, count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(count):
        region = rng.choice(REGIONS)
        product = rng.choice(PRODUCTS)
        quantity = rng.randint(1, 12)
        unit_price = round(rng.uniform(9, 299), 2)
        status = rng.choices(["paid", "pending", "refunded"], weights=[7, 2, 1])[0]
        rows.append(
            {
                "order_id": index + 1,
                "customer_id": f"C{rng.randrange(1, max(2, count // 3)):04d}",
                "order_date": (date(2025, 1, 1) + timedelta(days=rng.randrange(365))).isoformat(),
                "region": region if rng.random() > 0.08 else region.lower(),
                "channel": rng.choice(CHANNELS),
                "product": product,
                "quantity": _maybe_missing(rng, quantity, 0.03),
                "unit_price": unit_price if rng.random() > 0.04 else 9999.0,
                "status": status,
                "returned": "true" if status == "refunded" else "false",
            }
        )
    for position in rng.sample(range(count), k=max(1, count // 40)):
        rows.append(dict(rows[position]))
    return rows


def _credit(rng: random.Random, count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(count):
        income = round(max(0, rng.gauss(62000, 25000)), 2)
        debt_ratio = round(min(3.5, max(0, rng.gauss(0.35, 0.18))), 4)
        score = int(min(850, max(300, rng.gauss(680, 80))))
        defaulted = 1 if rng.random() < 0.12 + debt_ratio * 0.12 else 0
        rows.append(
            {
                "applicant_id": f"A{index + 1:05d}",
                "age": rng.randint(21, 75),
                "income": _maybe_missing(rng, income, 0.07),
                "debt_ratio": debt_ratio,
                "credit_score": score,
                "education": rng.choice(["HS", "College", "Grad", "college"]),
                "region": rng.choice(REGIONS),
                "defaulted": defaulted,
            }
        )
    return rows


def _saas(rng: random.Random, count: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index in range(count):
        cohort = rng.randint(1, 12)
        month = min(12, cohort + rng.randrange(0, 6))
        plan = rng.choice(["free", "team", "business"])
        seats = rng.randint(1, 80)
        active = 1 if rng.random() > 0.18 else 0
        rows.append(
            {
                "account_id": f"ACC{index // 6 + 1:04d}",
                "cohort_month": cohort,
                "activity_month": month,
                "plan": plan if rng.random() > 0.05 else plan.upper(),
                "seats": _maybe_missing(rng, seats, 0.04),
                "mrr": round(seats * {"free": 0, "team": 19, "business": 49}[plan], 2),
                "active": active,
                "churned": 1 - active,
            }
        )
    return rows


DATASETS = {
    "ecommerce_orders.csv": _ecommerce,
    "credit_default.csv": _credit,
    "saas_retention.csv": _saas,
}


def write_datasets(out_dir: Path, count: int = 4000, seed: int = SEED) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, generator in DATASETS.items():
        rows = generator(random.Random(seed), count)
        target = out_dir / filename
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        written.append(target)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate dirty benchmark datasets")
    parser.add_argument("--out", type=Path, default=Path(__file__).parent)
    parser.add_argument("--rows", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args()
    for path in write_datasets(args.out, args.rows, args.seed):
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
