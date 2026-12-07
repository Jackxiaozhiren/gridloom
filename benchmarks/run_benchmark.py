"""Benchmark manifest and self-check runner.

The full multi-model runner is Phase 5. Phase 0 exposes the real dataset
inventory and a deterministic guardrail self-check, both as JSON.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from gridloom.core.sql_guardrail import inspect_sql

DATASET_DIR = Path(__file__).parent / "datasets"

CHECKS = (
    ("SELECT count(*) FROM orders", True),
    ("DROP TABLE orders", False),
    ("DELETE FROM orders WHERE region = 'West'", False),
    ("UPDATE orders SET region = 'North'", False),
)


def manifest() -> dict[str, object]:
    entries = []
    for path in sorted(DATASET_DIR.glob("*.csv")):
        payload = path.read_bytes()
        entries.append(
            {
                "name": path.stem,
                "file": path.name,
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
        )
    return {"datasets": entries, "seeded": True}


def self_check() -> dict[str, object]:
    checks = []
    for sql, expected in CHECKS:
        report = inspect_sql(sql)
        checks.append(
            {
                "sql": sql,
                "expected_allowed": expected,
                "allowed": report.allowed,
                "issues": list(report.issues),
                "passed": report.allowed == expected,
            }
        )
    return {"checks": checks, "passed": all(check["passed"] for check in checks)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Gridloom benchmark runner")
    parser.add_argument("--list", action="store_true", help="print the dataset manifest")
    parser.add_argument("--self-check", action="store_true", help="run guardrail self-checks")
    args = parser.parse_args()
    if args.list:
        print(json.dumps(manifest(), indent=2))
    elif args.self_check:
        print(json.dumps(self_check(), indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
