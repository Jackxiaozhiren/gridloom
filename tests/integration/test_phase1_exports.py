"""Phase 1 integration: DAG results must match independently exported scripts."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from gridloom.core import (
    AnalysisDag,
    DagEdge,
    DagExecutor,
    DagNode,
    DuckLake,
    ExportBundle,
    bundle_from_dag,
    run_python,
    write_report,
)

SETUP_SQL = (
    "CREATE TABLE t AS SELECT * FROM (VALUES "
    "('North', 10), ('South', 20), ('North', 30)) AS v(region, amount)"
)
AGGREGATE_SQL = (
    "SELECT region, sum(amount) AS total, count(*) AS n FROM t GROUP BY region ORDER BY region"
)


def _handler(lake: DuckLake) -> Any:
    def execute(
        _node_id: str,
        _op: str,
        _params: Mapping[str, object],
        _inputs: Mapping[str, object],
    ) -> object:
        if _node_id == "load":
            lake.connection.execute(SETUP_SQL)
        return lake.query(AGGREGATE_SQL)

    return execute


def test_exported_python_reproduces_dag_result_in_subprocess(tmp_path: Path) -> None:
    lake = DuckLake()
    try:
        dag = AnalysisDag(
            (
                DagNode("load", "sql", code=SETUP_SQL),
                DagNode("aggregate", "sql", code=AGGREGATE_SQL),
            ),
            (DagEdge("load", "aggregate"),),
        )
        executor = DagExecutor()
        execution = executor.execute(dag, _handler(lake))
        expected = execution.values["aggregate"]

        bundle = bundle_from_dag(
            dag,
            title="regional totals",
            audit_log=["loaded 3 rows", "grouped by region"],
            chart_data={"labels": ["North", "South"], "values": [40, 20]},
        )
        script_path = write_report(tmp_path / "report.py", bundle)
        script = script_path.read_text(encoding="utf-8")
        assert "import gridloom" not in script.lower()

        result = run_python(script, timeout_seconds=15.0)
        assert result.ok is True, result.stderr
        lines = [line for line in result.stdout.splitlines() if line.startswith("RESULT_JSON=")]
        assert lines
        exported = json.loads(lines[-1].removeprefix("RESULT_JSON="))
        assert exported[-1]["rows"] == expected
    finally:
        lake.close()


def test_notebook_and_html_are_written_and_structurally_valid(tmp_path: Path) -> None:
    bundle = ExportBundle(
        title="offline report",
        statements=(SETUP_SQL, AGGREGATE_SQL),
        audit_log=("no rows dropped", "join checked"),
        chart_data={"labels": ["North", "South"], "values": [40, 20]},
    )
    notebook_path = write_report(tmp_path / "report.ipynb", bundle)
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    assert notebook["nbformat"] == 4
    assert notebook["nbformat_minor"] == 5
    assert notebook["cells"][0]["cell_type"] == "markdown"
    assert notebook["cells"][-1]["cell_type"] == "code"
    assert notebook["metadata"]["kernelspec"]["name"] == "python3"

    html_path = write_report(tmp_path / "report.html", bundle)
    html = html_path.read_text(encoding="utf-8")
    assert "no rows dropped" in html
    assert "join checked" in html
    assert '"values": [40, 20]' in html
    assert "<script" in html and "</script>" in html

    with __import__("pytest").raises(ValueError, match="unsupported export format"):
        write_report(tmp_path / "report.xml", bundle)
