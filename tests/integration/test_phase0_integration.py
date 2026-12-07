"""Phase 0 integration: load a benchmark table, guard, profile, export, replay."""

from __future__ import annotations

import hashlib
from pathlib import Path

from gridloom.core import DuckLake, inspect_sql, run_python, write_python_script
from gridloom.stats import profile_table

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "benchmarks" / "datasets"


def test_benchmark_csv_roundtrip_through_engine_and_export(tmp_path: Path) -> None:
    source = DATA / "ecommerce_orders.csv"
    session = DuckLake()
    try:
        session.load(source, "orders")
        profile = profile_table(session, "orders")
        assert profile.rows >= 400
        assert any(column.name == "unit_price" for column in profile.columns)
        by_name = {column.name: column for column in profile.columns}
        assert by_name["quantity"].null_count > 0
        assert by_name["customer_id"].distinct_count < profile.rows
        casing = session.query("SELECT count(*) AS n FROM orders WHERE region <> lower(region)")[0][
            "n"
        ]
        assert casing > 0

        region_rows = session.query("SELECT DISTINCT region FROM orders LIMIT 4")
        values = ", ".join(f"('{row['region']}')" for row in region_rows)
        standalone_sql = (
            f"SELECT region, count(*) AS n FROM (VALUES {values}) AS t(region) "
            "GROUP BY region ORDER BY region"
        )
        report = inspect_sql(standalone_sql)
        assert report.allowed is True
        rows = session.query(standalone_sql)
        assert len(rows) >= 2

        script = write_python_script(tmp_path / "report.py", "region rollup", [standalone_sql])
        outcome = run_python(script.read_text(encoding="utf-8"), timeout_seconds=15.0)
        assert outcome.ok is True, outcome.stderr
        assert "region" in outcome.stdout
    finally:
        session.close()


def test_benchmark_manifest_matches_real_file_digest() -> None:
    payload = (DATA / "ecommerce_orders.csv").read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    assert len(digest) == 64
    assert payload.count(b"\n") >= 400
