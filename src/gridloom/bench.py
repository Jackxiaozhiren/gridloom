"""Synthetic benchmark workload for ``gridloom bench``.

The dataset is generated in memory so the repository stays small and runs stay
reproducible. Suites assert structural expectations (row/column shape); the
digest is reported for regression comparisons between machines.
"""

from __future__ import annotations

import hashlib
import json
import random
import statistics
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from .engine.pipeline import run_pipeline
from .engine.spec import parse_spec
from .engine.table import Table, from_records
from .io import read_csv_text

REGIONS = ("North", "South", "East", "West", "Central")
CHANNELS = ("Direct", "Partner", "Online")
PRODUCTS = ("Loom Pro", "Loom Lite", "Thread Kit", "Warp Pack")
STATUSES = ("paid", "paid", "paid", "pending", "pending", "refunded")


@dataclass(frozen=True)
class Suite:
    name: str
    description: str
    steps: list[dict[str, Any]]
    expect_rows: int | None = None
    expect_columns: tuple[str, ...] | None = None
    needs_regions: bool = False


SUITES: tuple[Suite, ...] = (
    Suite(
        name="ingest",
        description="parse a 50k-row CSV into typed rows",
        steps=[],
    ),
    Suite(
        name="filter-sort",
        description="filter, derive revenue, sort descending, keep 100",
        steps=[
            {"op": "filter", "where": "status != 'refunded'"},
            {"op": "derive", "name": "revenue", "expr": "quantity * unit_price"},
            {"op": "sort", "by": "revenue", "desc": True},
            {"op": "limit", "n": 100},
        ],
        expect_rows=100,
        expect_columns=("revenue",),
    ),
    Suite(
        name="groupby",
        description="aggregate revenue/count by region and channel",
        steps=[
            {"op": "derive", "name": "revenue", "expr": "quantity * unit_price"},
            {
                "op": "aggregate",
                "group_by": ["region", "channel"],
                "metrics": [
                    {"name": "revenue", "agg": "sum", "column": "revenue"},
                    {"name": "orders", "agg": "count"},
                    {"name": "avg_price", "agg": "avg", "column": "unit_price"},
                ],
            },
            {"op": "sort", "by": "revenue", "desc": True},
        ],
        expect_rows=len(REGIONS) * len(CHANNELS),
        expect_columns=("revenue", "orders", "avg_price"),
    ),
    Suite(
        name="join",
        description="left join region metadata, then roll up by manager",
        steps=[
            {"op": "derive", "name": "revenue", "expr": "quantity * unit_price"},
            {
                "op": "join",
                "right": "regions.csv",
                "left_on": "region",
                "right_on": "region",
                "how": "left",
            },
            {
                "op": "aggregate",
                "group_by": ["manager"],
                "metrics": [
                    {"name": "revenue", "agg": "sum", "column": "revenue"},
                    {"name": "orders", "agg": "count"},
                ],
            },
        ],
        expect_rows=len(REGIONS),
        expect_columns=("manager", "revenue"),
        needs_regions=True,
    ),
    Suite(
        name="pivot",
        description="pivot revenue by region x status",
        steps=[
            {"op": "derive", "name": "revenue", "expr": "quantity * unit_price"},
            {
                "op": "pivot",
                "index": ["region"],
                "columns": "status",
                "values": "revenue",
                "agg": "sum",
                "fill": 0,
            },
        ],
        expect_rows=len(REGIONS),
        expect_columns=("paid", "pending", "refunded"),
    ),
)


def generate_orders(rows: int = 50_000, seed: int = 7) -> Table:
    rng = random.Random(seed)
    start = date(2025, 1, 1)
    records = []
    for index in range(rows):
        records.append(
            {
                "order_id": index + 1,
                "order_date": start + timedelta(days=rng.randrange(450)),
                "region": rng.choice(REGIONS),
                "channel": rng.choice(CHANNELS),
                "product": rng.choice(PRODUCTS),
                "quantity": rng.randint(1, 12),
                "unit_price": round(rng.uniform(9, 299), 2),
                "status": rng.choice(STATUSES),
                "customer_id": f"C{rng.randrange(1, 9000):05d}",
            }
        )
    return from_records(records)


def regions_table() -> Table:
    return from_records(
        [
            {"region": name, "manager": f"{name} lead", "quota": 100000 + i * 5000}
            for i, name in enumerate(REGIONS)
        ]
    )


def _digest(table: Table) -> str:
    payload = json.dumps(table.records(), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _csv_text(table: Table) -> str:
    lines = [",".join(table.columns)]
    for row in table.rows:
        lines.append(",".join(str(row.get(name, "")) for name in table.columns))
    return "\n".join(lines)


@dataclass
class SuiteReport:
    name: str
    description: str
    repeats: int
    p50_ms: float
    p95_ms: float
    min_ms: float
    max_ms: float
    rows_out: int
    rows_per_s: float
    ok: bool
    problems: list[str] = field(default_factory=list)
    digest: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "repeats": self.repeats,
            "p50_ms": round(self.p50_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
            "min_ms": round(self.min_ms, 2),
            "max_ms": round(self.max_ms, 2),
            "rows_out": self.rows_out,
            "rows_per_s": round(self.rows_per_s, 1),
            "ok": self.ok,
            "problems": self.problems,
            "digest": self.digest,
        }


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))
    return ordered[position]


def run_bench(
    rows: int = 50_000,
    repeat: int = 3,
    warmup: int = 1,
    only: str | None = None,
    seed: int = 7,
) -> dict[str, Any]:
    if repeat < 1:
        raise ValueError("repeat must be >= 1")
    table = generate_orders(rows=rows, seed=seed)
    csv_text = _csv_text(table)
    regions = regions_table()

    selected = [suite for suite in SUITES if only in (None, suite.name)]
    if only and not selected:
        names = ", ".join(suite.name for suite in SUITES)
        raise ValueError(f"unknown suite {only!r}; available: {names}")

    reports: list[SuiteReport] = []
    for suite in selected:
        spec = parse_spec(list(suite.steps))
        timings: list[float] = []
        rows_out = 0
        digest = ""

        def once(suite: Suite = suite, spec: Any = spec) -> Any:
            if suite.name == "ingest":
                return read_csv_text(csv_text)
            load = (lambda path: regions) if suite.needs_regions else None
            return run_pipeline(table, spec, load=load)

        for _ in range(warmup):
            once()

        produced: Table | None = None
        for _ in range(repeat):
            started = time.perf_counter()
            outcome = once()
            timings.append((time.perf_counter() - started) * 1000)
            produced = outcome if isinstance(outcome, Table) else outcome.table
            rows_out = len(produced)
            digest = _digest(produced)

        problems: list[str] = []
        if suite.expect_rows is not None and rows_out != suite.expect_rows:
            problems.append(f"expected {suite.expect_rows} rows, got {rows_out}")
        if suite.expect_columns is not None and produced is not None:
            columns = set(produced.columns)
            for name in suite.expect_columns:
                if name not in columns:
                    problems.append(f"missing expected column {name!r}")

        p50 = statistics.median(timings)
        seconds = p50 / 1000 if p50 else 0
        reports.append(
            SuiteReport(
                name=suite.name,
                description=suite.description,
                repeats=repeat,
                p50_ms=p50,
                p95_ms=_percentile(timings, 0.95),
                min_ms=min(timings),
                max_ms=max(timings),
                rows_out=rows_out,
                rows_per_s=(rows_out / seconds) if seconds else 0.0,
                ok=not problems,
                problems=problems,
                digest=digest,
            )
        )

    return {
        "dataset": {
            "rows": rows,
            "columns": [
                {"name": name, "dtype": table.dtypes.get(name, "text")} for name in table.columns
            ],
            "seed": seed,
        },
        "suites": [report.as_dict() for report in reports],
        "ok": all(report.ok for report in reports),
    }


def format_bench(payload: dict[str, Any]) -> str:
    header = (
        f"dataset: {payload['dataset']['rows']} rows, "
        f"{len(payload['dataset']['columns'])} columns\n"
    )
    rows = [
        ("suite", "p50 ms", "p95 ms", "rows out", "rows/s", "ok"),
    ]
    for report in payload["suites"]:
        rows.append(
            (
                report["name"],
                f"{report['p50_ms']:.1f}",
                f"{report['p95_ms']:.1f}",
                str(report["rows_out"]),
                f"{report['rows_per_s']:.0f}",
                "yes" if report["ok"] else "no",
            )
        )
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = [header]
    for position, row in enumerate(rows):
        lines.append(
            "  ".join(
                cell.ljust(widths[i]) if i < len(row) - 1 else cell for i, cell in enumerate(row)
            )
        )
        if position == 0:
            lines.append("  ".join("-" * width for width in widths))
    for report in payload["suites"]:
        for problem in report["problems"]:
            lines.append(f"! {report['name']}: {problem}")
    return "\n".join(lines)
