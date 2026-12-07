"""Core data, DAG, guardrail, sandbox and export primitives.

Everything here is importable and usable without FastAPI or a browser. The
server and web client are thin adapters over these primitives.
"""

from __future__ import annotations

from .dag import AnalysisDag, DagCache, DagEdge, DagExecution, DagExecutor, DagNode
from .data_engine import (
    ColumnProfile,
    ColumnSchema,
    DuckLake,
    TableHandle,
    TablePreview,
)
from .exporter import (
    ExportBundle,
    bundle_from_dag,
    to_html,
    to_notebook,
    to_python_script,
    write_python_script,
    write_report,
)
from .sandbox import SandboxPolicy, SandboxResult, run_python
from .sql_guardrail import (
    AuditObservations,
    GuardrailReport,
    audit_execution,
    audit_join,
    check_join_inflation,
    check_missing_fraction,
    check_small_groups,
    check_survivor_bias,
    detect_simpson_paradox,
    inspect_sql,
)

__all__ = [
    "AnalysisDag",
    "AuditObservations",
    "ColumnProfile",
    "ColumnSchema",
    "DagCache",
    "DagEdge",
    "DagExecution",
    "DagExecutor",
    "DagNode",
    "DuckLake",
    "ExportBundle",
    "GuardrailReport",
    "SandboxPolicy",
    "SandboxResult",
    "TableHandle",
    "TablePreview",
    "audit_execution",
    "audit_join",
    "bundle_from_dag",
    "check_join_inflation",
    "check_missing_fraction",
    "check_small_groups",
    "check_survivor_bias",
    "detect_simpson_paradox",
    "inspect_sql",
    "run_python",
    "to_html",
    "to_notebook",
    "to_python_script",
    "write_python_script",
    "write_report",
]
