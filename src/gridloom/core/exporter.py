"""Export an analysis as executable Python, a notebook, or an offline HTML report.

Generated artefacts never import Gridloom. Python exports are standalone
scripts that rebuild their own in-memory DuckDB database and print machine
readable ``RESULT_JSON`` lines, so an independent subprocess can reproduce the
exact values computed in memory by the DAG executor.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .dag import AnalysisDag


@dataclass(frozen=True)
class ExportBundle:
    """Everything needed to render the three export formats."""

    title: str
    statements: tuple[str, ...]
    audit_log: tuple[str, ...] = ()
    chart_data: Mapping[str, object] = field(default_factory=dict)


def _bundle(
    title: str | ExportBundle,
    statements: Sequence[str] | None,
    audit_log: Sequence[str],
    chart_data: Mapping[str, object] | None,
) -> ExportBundle:
    if isinstance(title, ExportBundle):
        return title
    if not title.strip():
        raise ValueError("title must not be empty")
    if statements is None:
        raise ValueError("statements are required when title is a string")
    return ExportBundle(
        title=title,
        statements=tuple(statements),
        audit_log=tuple(audit_log),
        chart_data=dict(chart_data or {}),
    )


def to_python_script(
    title: str | ExportBundle,
    statements: Sequence[str] | None = None,
    *,
    audit_log: Sequence[str] = (),
    chart_data: Mapping[str, object] | None = None,
) -> str:
    """Render a standalone, executable DuckDB script."""
    bundle = _bundle(title, statements, audit_log, chart_data)
    audit = "".join(f"# AUDIT: {line}\n" for line in bundle.audit_log)
    blocks: list[str] = []
    for index, statement in enumerate(bundle.statements, start=1):
        blocks.append(
            f"""statement_{index} = {statement!r}
cursor_{index} = connection.execute(statement_{index})
columns_{index} = [str(item[0]) for item in cursor_{index}.description or []]
rows_{index} = [dict(zip(columns_{index}, row, strict=False)) for row in cursor_{index}.fetchall()]
results.append({{"statement": statement_{index}, "columns": columns_{index}, "rows": rows_{index}}})
"""
        )
    body = (
        "\n".join(blocks)
        if blocks
        else "results.append({'statement': '', 'columns': [], 'rows': []})\n"
    )
    return f'''"""Exported Gridloom analysis: {bundle.title.replace('"""', "'")}"""

from __future__ import annotations

import json

import duckdb

connection = duckdb.connect(":memory:")
{audit}results = []
{body}
print("RESULT_JSON=" + json.dumps(results, ensure_ascii=False, sort_keys=True, default=str))
connection.close()
'''


def to_notebook(
    title: str | ExportBundle,
    statements: Sequence[str] | None = None,
    *,
    audit_log: Sequence[str] = (),
    chart_data: Mapping[str, object] | None = None,
) -> str:
    """Render a valid nbformat 4.5 notebook document."""
    bundle = _bundle(title, statements, audit_log, chart_data)
    script = to_python_script(bundle)
    cells = [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [f"# {bundle.title}\n", "\n", "Exported by Gridloom.\n"],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [f"AUDIT: {line}\n" for line in bundle.audit_log] or ["No audit entries.\n"],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": script.splitlines(keepends=True),
        },
    ]
    notebook = {
        "cells": cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": "3.11"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return json.dumps(notebook, ensure_ascii=False, indent=1)


def to_html(
    title: str | ExportBundle,
    statements: Sequence[str] | None = None,
    *,
    audit_log: Sequence[str] = (),
    chart_data: Mapping[str, object] | None = None,
) -> str:
    """Render a single-file offline report with embedded audit and chart data."""
    bundle = _bundle(title, statements, audit_log, chart_data)
    payload = {
        "title": bundle.title,
        "statements": list(bundle.statements),
        "audit_log": list(bundle.audit_log),
        "chart_data": dict(bundle.chart_data),
    }
    embedded = json.dumps(payload, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    audit_lines = (
        "".join(
            f"<li>{line.replace('&', '&amp;').replace('<', '&lt;')}</li>"
            for line in bundle.audit_log
        )
        or "<li>No audit entries</li>"
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{bundle.title.replace("<", "&lt;")} - Gridloom report</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #1a1d21; }}
    h1 {{ font-size: 1.6rem; }} h2 {{ font-size: 1.1rem; margin-top: 2rem; }}
    .bar {{ display: flex; align-items: center; gap: .5rem; margin: .35rem 0; }}
    .bar-label {{ width: 9rem; font-family: ui-monospace, monospace; font-size: .8rem; }}
    .bar-fill {{ background: #0f6b5c; height: 10px; border-radius: 999px; }}
    .track {{ background: #edf1ef; flex: 1; border-radius: 999px; }}
    pre {{ background: #f4f5f5; padding: 1rem; overflow-x: auto; }}
    @media (prefers-color-scheme: dark) {{
      body {{ background: #111417; color: #e8e8e5; }}
      pre {{ background: #1c2025; }}
    }}
  </style>
</head>
<body>
  <h1>{bundle.title.replace("<", "&lt;")}</h1>
  <p>Offline Gridloom report. All data is embedded; no backend or network is required.</p>
  <h2>Audit log</h2>
  <ul>{audit_lines}</ul>
  <h2>Charts</h2>
  <div id="chart"></div>
  <h2>Statements</h2>
  <pre id="statements"></pre>
  <script type="application/json" id="gridloom-data">{embedded}</script>
  <script>
    const data = JSON.parse(document.getElementById('gridloom-data').textContent);
    document.getElementById('statements').textContent = data.statements.join('\\n\\n');
    const chart = data.chart_data || {{}};
    const labels = chart.labels || [];
    const values = chart.values || [];
    const peak = Math.max(...values.map(Math.abs), 0);
    const root = document.getElementById('chart');
    labels.forEach((label, index) => {{
      const row = document.createElement('div');
      row.className = 'bar';
      const name = document.createElement('span');
      name.className = 'bar-label';
      name.textContent = String(label);
      const track = document.createElement('span');
      track.className = 'track';
      const fill = document.createElement('span');
      fill.className = 'bar-fill';
      fill.style.width = (peak ? Math.max(2, Math.abs(values[index]) / peak * 100) : 0) + '%';
      track.appendChild(fill);
      const value = document.createElement('span');
      value.textContent = String(values[index]);
      row.append(name, track, value);
      root.appendChild(row);
    }});
  </script>
</body>
</html>
"""


def bundle_from_dag(
    dag: AnalysisDag,
    *,
    title: str,
    audit_log: Sequence[str] = (),
    chart_data: Mapping[str, object] | None = None,
) -> ExportBundle:
    """Collect SQL/code nodes from a DAG into an export bundle."""
    statements = tuple(
        node.code for node in dag.nodes if node.code.strip() and node.op in {"sql", "python"}
    )
    return ExportBundle(
        title=title,
        statements=statements,
        audit_log=tuple(audit_log),
        chart_data=dict(chart_data or {}),
    )


def write_report(path: str | Path, bundle: ExportBundle) -> Path:
    """Write the export format inferred from *path*'s suffix."""
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower()
    if suffix == ".py":
        content = to_python_script(bundle)
    elif suffix == ".ipynb":
        content = to_notebook(bundle)
    elif suffix in {".html", ".htm"}:
        content = to_html(bundle)
    else:
        raise ValueError(f"unsupported export format {suffix!r}; use .py, .ipynb or .html")
    target.write_text(content, encoding="utf-8")
    return target


def write_python_script(path: str | Path, title: str, statements: Sequence[str]) -> Path:
    """Backward-compatible Python-only exporter."""
    return write_report(path, ExportBundle(title=title, statements=tuple(statements)))


def write_notebook(path: str | Path, bundle: ExportBundle) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_notebook(bundle), encoding="utf-8")
    return target


def write_html_report(path: str | Path, bundle: ExportBundle) -> Path:
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(to_html(bundle), encoding="utf-8")
    return target
