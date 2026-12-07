"""Phase 1 unit tests for the five core modules."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from gridloom.core import (
    AnalysisDag,
    DagCache,
    DagEdge,
    DagExecutor,
    DagNode,
    DuckLake,
    SandboxPolicy,
    audit_execution,
    audit_join,
    check_small_groups,
    check_survivor_bias,
    detect_simpson_paradox,
    inspect_sql,
    run_python,
    to_html,
    to_notebook,
    to_python_script,
)


# ---------------------------------------------------------------- data engine
def test_register_csv_schema_preview_and_stream(tmp_path: Path) -> None:
    source = tmp_path / "orders.csv"
    source.write_text(
        "id,region,amount\n1,North,10.5\n2,South,20\n3,North,30\n4,West,40\n5,South,50\n",
        encoding="utf-8",
    )
    lake = DuckLake()
    try:
        handle = lake.register(source, "orders")
        assert handle.rows == 5
        assert [column.name for column in handle.columns] == ["id", "region", "amount"]
        assert lake.handle("orders") == handle
        assert lake.tables() == (handle,)
        assert len(lake.schema("orders")) == 3

        preview = lake.preview("orders", offset=1, limit=2, order_by="id")
        assert preview.total_rows == 5
        assert preview.offset == 1
        assert preview.limit == 2
        assert [row["id"] for row in preview.rows] == [2, 3]

        batches = list(lake.iter_batches("orders", batch_size=2))
        assert [len(batch) for batch in batches] == [2, 2, 1]
        assert sum(len(batch) for batch in batches) == 5
    finally:
        lake.close()


def test_register_parquet_and_excel_without_network(tmp_path: Path) -> None:
    parquet = tmp_path / "mini.parquet"
    pq.write_table(pa.table({"region": ["North", "South"], "amount": [1.5, 2.5]}), parquet)
    excel = tmp_path / "mini.xlsx"
    pd.DataFrame({"region": ["North", "South"], "amount": [3, 4]}).to_excel(
        excel, index=False, sheet_name="data"
    )

    lake = DuckLake()
    try:
        parquet_handle = lake.register(parquet, "pq_table")
        assert parquet_handle.rows == 2
        assert lake.preview("pq_table").rows[0]["amount"] == 1.5

        excel_handle = lake.register(excel, "xl_table", sheet="data")
        assert excel_handle.rows == 2
        assert excel_handle.source.endswith("data")
        assert lake.preview("xl_table", order_by="region").rows[0]["region"] == "North"
    finally:
        lake.close()


def test_data_engine_rejects_bad_inputs_and_arguments(tmp_path: Path) -> None:
    odd = tmp_path / "notes.txt"
    odd.write_text("hello", encoding="utf-8")
    lake = DuckLake()
    try:
        with pytest.raises(ValueError, match="unsupported input format"):
            lake.register(odd, "notes")
        with pytest.raises(FileNotFoundError):
            lake.register(tmp_path / "missing.csv", "missing")
        with pytest.raises(ValueError, match="unsafe SQL identifier"):
            lake.register(odd, "bad; DROP TABLE")
        with pytest.raises(KeyError):
            lake.handle("absent")
        source = tmp_path / "mini.csv"
        source.write_text("a\n1\n2\n", encoding="utf-8")
        lake.register(source, "mini")
        with pytest.raises(ValueError, match="offset"):
            lake.preview("mini", offset=-1)
        with pytest.raises(ValueError, match="limit"):
            lake.preview("mini", limit=0)
        with pytest.raises(ValueError, match="batch_size"):
            list(lake.iter_batches("mini", batch_size=0))
        assert lake.profile("mini")[0].name == "a"
    finally:
        lake.close()


# ------------------------------------------------------------------------ dag
def test_dag_incremental_recompute_proves_upstream_cache_hit() -> None:
    calls: dict[str, int] = {}

    def handler(
        node_id: str,
        _op: str,
        _params: object,
        inputs: object,
    ) -> object:
        calls[node_id] = calls.get(node_id, 0) + 1
        return f"{node_id}:{len(inputs)}"

    dag = AnalysisDag(
        (
            DagNode("A", "load", code="load data"),
            DagNode("B", "sql", code="SELECT 1"),
            DagNode("C", "chart", code="draw"),
        ),
        (DagEdge("A", "B"), DagEdge("B", "C")),
    )
    cache = DagCache()
    executor = DagExecutor(cache)
    first = executor.execute(dag, handler)
    assert first.executed == ("A", "B", "C")
    assert first.execution_counts == {"A": 1, "B": 1, "C": 1}

    changed = dag.with_node(dag.node("B").with_code("SELECT 2"))
    assert changed.node("B").content_hash({}) != dag.node("B").content_hash({})
    second = executor.execute(changed, handler)
    assert second.cache_hits == ("A",)
    assert second.executed == ("B", "C")
    assert calls["A"] == 1
    assert calls["B"] == 2
    assert calls["C"] == 2
    assert len(cache) == 5


def test_dag_hash_updates_with_params_upstream_and_rejects_cycles() -> None:
    node = DagNode("A", "sql", {"limit": 1}, "SELECT 1")
    assert node.with_params({"limit": 2}).content_hash({}) != node.content_hash({})
    assert node.with_code("SELECT 2").content_hash({}) != node.content_hash({})
    assert node.content_hash({"up": "1"}) != node.content_hash({"up": "2"})

    dag = AnalysisDag((DagNode("a", "sql"), DagNode("b", "sql")), (DagEdge("a", "b"),))
    with pytest.raises(KeyError):
        dag.node("missing")
    with pytest.raises(KeyError):
        dag.with_node(DagNode("missing", "sql"))
    cyclic = AnalysisDag(
        (DagNode("a", "sql"), DagNode("b", "sql")),
        (DagEdge("a", "b"), DagEdge("b", "a")),
    )
    with pytest.raises(ValueError, match="cycle"):
        cyclic.validate()
    with pytest.raises(ValueError, match="unknown node"):
        AnalysisDag((DagNode("a", "sql"),), (DagEdge("a", "ghost"),)).validate()


# ------------------------------------------------------------------ guardrail
@pytest.mark.parametrize(
    ("sql", "allowed"),
    [
        ("SELECT * FROM orders", True),
        ("WITH x AS (SELECT 1 AS n) SELECT * FROM x", True),
        ("DROP TABLE orders", False),
        ("DELETE FROM orders WHERE region = 'West'", False),
        ("UPDATE orders SET amount = 0", False),
        ("INSERT INTO orders VALUES (1)", False),
        ("SELECT * FROM", False),
        ("", False),
    ],
)
def test_sql_readonly_ast_rejects_writes_and_parse_errors(sql: str, allowed: bool) -> None:
    report = inspect_sql(sql)
    assert report.allowed is allowed
    assert report.as_dict()["allowed"] is allowed


def test_join_detection_and_inflation_warning() -> None:
    sql = "SELECT * FROM orders o JOIN regions r ON o.region = r.region"
    report = inspect_sql(sql)
    assert report.join_count == 1
    assert report.allowed is True
    audited = audit_join(sql, 100, 350)
    assert audited.allowed is True
    assert any("3.50x" in warning for warning in audited.warnings)
    assert not any("join inflated" in warning for warning in audit_join(sql, 100, 120).warnings)


def test_simpson_survivorship_and_small_group_warnings() -> None:
    assert detect_simpson_paradox(0.8, {"A": -0.3, "B": -0.2}) is not None
    assert detect_simpson_paradox(0.8, {"A": 0.3, "B": -0.2}) is None
    assert detect_simpson_paradox(0.0, {"A": -0.3}) is None
    assert detect_simpson_paradox(0.5, {}) is None

    assert check_survivor_bias(100, 79) is not None
    assert check_survivor_bias(100, 85) is None
    assert check_survivor_bias(0, 0) is None
    assert any("fewer than 30" in warning for warning in check_small_groups([10, 40]))
    assert check_small_groups([40, 50]) == ()


def test_audit_execution_combines_all_four_checks() -> None:
    from gridloom.core import AuditObservations

    report = audit_execution(
        "SELECT * FROM a JOIN b ON a.id = b.id",
        AuditObservations(
            rows_before=100,
            rows_after=70,
            join_rows_before=100,
            join_rows_after=260,
            overall_effect=0.7,
            group_effects={"A": -0.2, "B": -0.4},
            group_sizes=[12, 45],
        ),
    )
    assert report.allowed is True
    assert len(report.warnings) >= 4


# -------------------------------------------------------------------- sandbox
def test_sandbox_success_exception_and_structured_traceback() -> None:
    ok = run_python("print(6 * 7)")
    assert ok.ok is True and ok.stdout.strip() == "42"
    assert ok.exception is None

    failure = run_python("raise ValueError('bad value')")
    assert failure.ok is False
    assert failure.exception is not None and "bad value" in failure.exception
    assert failure.traceback is not None and "ValueError" in failure.traceback


def test_sandbox_kills_infinite_loop_on_timeout() -> None:
    started = __import__("time").perf_counter()
    result = run_python("while True:\n    pass\n", policy=SandboxPolicy(timeout_seconds=0.5))
    elapsed = __import__("time").perf_counter() - started
    assert result.timed_out is True
    assert result.ok is False
    assert "timed out" in result.stderr
    assert elapsed < 3.0


def test_sandbox_blocks_dangerous_imports_and_calls() -> None:
    blocked_import = run_python("import os\nprint(os.getcwd())")
    assert blocked_import.ok is False
    assert "forbidden import" in blocked_import.stderr

    blocked_call = run_python("open('/etc/passwd').read()")
    assert blocked_call.ok is False
    assert "forbidden call" in blocked_call.stderr

    assert run_python("   ").ok is False


# ------------------------------------------------------------------- exporter
def test_exporters_render_clean_python_notebook_and_html() -> None:
    script = to_python_script("demo", ["SELECT 1 AS value"])
    assert "import duckdb" in script
    assert "import gridloom" not in script.lower()
    assert "AUDIT:" in to_python_script("demo", ["SELECT 1"], audit_log=["cleaned 3 rows"])

    notebook = to_notebook("demo", ["SELECT 1"])
    assert '"nbformat": 4' in notebook
    assert '"cells"' in notebook and '"kernelspec"' in notebook

    html = to_html(
        "demo",
        ["SELECT 1"],
        audit_log=["dropped 2 rows"],
        chart_data={"labels": ["A"], "values": [1]},
    )
    assert "<!doctype html>" in html
    assert "dropped 2 rows" in html
    assert "gridloom-data" in html
    assert "http://" not in html and "https://" not in html


def test_sandbox_terminate_has_windows_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    from gridloom.core import sandbox

    class FakeProcess:
        killed = False

        def poll(self) -> None:
            return None

        def kill(self) -> None:
            self.killed = True

    monkeypatch.setattr(sandbox, "_POSIX", False)
    process = FakeProcess()
    sandbox._terminate(process)  # type: ignore[arg-type]
    assert process.killed is True
