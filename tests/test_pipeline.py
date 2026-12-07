from __future__ import annotations

import json

import pytest

from gridloom.engine.pipeline import execute, make_loader, run_pipeline
from gridloom.engine.spec import parse_spec
from gridloom.engine.table import from_records
from gridloom.errors import DataError, SpecError

ROWS = [
    {"region": "North", "amount": 100, "status": "paid"},
    {"region": "South", "amount": 40, "status": "paid"},
    {"region": "North", "amount": 60, "status": "refunded"},
]


def table():
    return from_records(ROWS)


def test_multi_step_run_records_timings():
    spec = parse_spec(
        [
            {"op": "filter", "where": "status == 'paid'"},
            {
                "op": "aggregate",
                "group_by": ["region"],
                "metrics": [{"name": "total", "agg": "sum", "column": "amount"}],
            },
            {"op": "sort", "by": "total", "desc": True},
        ]
    )
    result = run_pipeline(table(), spec)
    assert result.row_count == 2
    assert result.input_rows == 3
    assert result.table.rows[0]["total"] == 100
    assert [timing.op for timing in result.timings] == ["filter", "aggregate", "sort"]
    assert result.elapsed_ms >= 0
    assert result.summary()["rows"] == 2


def test_failures_point_at_the_offending_step():
    spec = parse_spec([{"op": "limit", "n": 1}, {"op": "filter", "where": "missing > 1"}])
    with pytest.raises(SpecError) as excinfo:
        run_pipeline(table(), spec)
    assert excinfo.value.step == 1
    assert "step 2" in str(excinfo.value)


def test_strict_expressions_fail_loudly():
    spec = parse_spec([{"op": "derive", "name": "bad", "expr": "region + 1"}])
    lenient = run_pipeline(table(), spec)
    assert lenient.table.rows[0]["bad"] is None
    with pytest.raises(SpecError):
        run_pipeline(table(), spec, strict=True)


def test_execute_resolves_bundled_sample_names(tmp_path):
    spec = {"source": "orders.csv", "steps": [{"op": "limit", "n": 3}]}
    result = execute(spec, base_dir=tmp_path)
    assert result.row_count == 3
    assert result.table.columns[:2] == ["order_id", "order_date"]


def test_execute_loads_joins_relative_to_base_dir(tmp_path):
    left = tmp_path / "left.csv"
    left.write_text("region,amount\nNorth,10\nSouth,20\n", encoding="utf-8")
    right = tmp_path / "right.csv"
    right.write_text("region,manager\nNorth,Ada\n", encoding="utf-8")
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(
        json.dumps(
            {
                "source": "left.csv",
                "steps": [
                    {
                        "op": "join",
                        "right": "right.csv",
                        "left_on": "region",
                        "right_on": "region",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    result = execute(spec_path.read_text(), base_dir=tmp_path)
    assert "manager" in result.table.columns
    assert result.table.rows[-1]["manager"] is None


def test_loader_refuses_paths_outside_roots(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "secret.csv"
    outside.write_text("a\n1\n", encoding="utf-8")
    loader = make_loader(root, [root])
    with pytest.raises(DataError):
        loader("../secret.csv")


def test_execute_without_source_reports_actionable_error(tmp_path):
    with pytest.raises(SpecError) as excinfo:
        execute({"steps": []}, base_dir=tmp_path)
    assert "--input" in str(excinfo.value)


def test_empty_result_adds_warning():
    spec = parse_spec([{"op": "filter", "where": "amount > 10000"}])
    result = run_pipeline(table(), spec)
    assert result.row_count == 0
    assert any("no rows" in warning for warning in result.warnings)
