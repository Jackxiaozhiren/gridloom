"""Phase 0 unit smoke tests: every assertion exercises real code paths."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gridloom.agent import NullLLMClient, plan_from_json
from gridloom.core import (
    AnalysisDag,
    DagEdge,
    DagNode,
    DuckLake,
    check_join_inflation,
    inspect_sql,
    run_python,
    to_python_script,
    write_python_script,
)

ROOT = Path(__file__).resolve().parents[2]


def test_ducklake_loads_csv_and_profiles_columns(tmp_path: Path) -> None:
    source = tmp_path / "mini.csv"
    source.write_text("id,amount,region\n1,10.5,North\n2,,South\n3,7.5,North\n", encoding="utf-8")
    session = DuckLake()
    try:
        session.load(source, "mini")
        assert session.row_count("mini") == 3
        profiles = {column.name: column for column in session.profile("mini")}
        assert profiles["amount"].null_count == 1
        assert profiles["region"].distinct_count == 2
        rows = session.query("SELECT sum(amount) AS total FROM mini")
        assert rows[0]["total"] == pytest.approx(18.0)
    finally:
        session.close()


def test_dag_topo_order_and_cycle_rejection() -> None:
    dag = AnalysisDag(
        (
            DagNode("load", "load_csv"),
            DagNode("clean", "filter"),
            DagNode("plot", "chart"),
        ),
        (DagEdge("load", "clean"), DagEdge("clean", "plot")),
    )
    dag.validate()
    assert dag.topo_order() == ("load", "clean", "plot")
    cyclic = AnalysisDag(
        (DagNode("a", "sql"), DagNode("b", "sql")),
        (DagEdge("a", "b"), DagEdge("b", "a")),
    )
    with pytest.raises(ValueError, match="cycle"):
        cyclic.topo_order()


def test_sql_guardrail_blocks_writes() -> None:
    assert inspect_sql("SELECT * FROM orders").allowed is True
    drop = inspect_sql("DROP TABLE orders")
    assert drop.allowed is False
    assert any("DROP" in issue for issue in drop.issues)
    assert inspect_sql("SELECT * FROM").allowed is False


def test_join_inflation_warning() -> None:
    warning = check_join_inflation(100, 350)
    assert warning is not None and "3.50x" in warning
    assert check_join_inflation(100, 120) is None


def test_sandbox_executes_real_code() -> None:
    result = run_python("print(6 * 7)")
    assert result.ok is True
    assert result.stdout.strip() == "42"
    assert result.duration_ms >= 0


def test_export_script_is_executable(tmp_path: Path) -> None:
    script = to_python_script("smoke", ["SELECT 1 AS value"])
    assert "import duckdb" in script
    path = write_python_script(tmp_path / "export.py", "smoke", ["SELECT 1 AS value"])
    result = run_python(path.read_text(encoding="utf-8"), timeout_seconds=15.0)
    assert result.ok is True, result.stderr
    assert "value" in result.stdout


def test_agent_planner_parses_dag_document() -> None:
    dag = plan_from_json(
        '{"nodes":[{"id":"load","op":"sql","kind":"clean","sql":"SELECT 1"},'
        '{"id":"aggregate","op":"sql","kind":"aggregate","sql":"SELECT 2"}],'
        '"edges":[{"source":"load","target":"aggregate"}]}'
    )
    assert dag.topo_order() == ("load", "aggregate")
    assert dag.nodes[1].params["sql"] == "SELECT 2"


def test_zero_llm_mode_is_deterministic() -> None:
    payload = NullLLMClient().complete("draft a DAG")
    assert json.loads(payload)["nodes"][0]["op"] == "sql"
