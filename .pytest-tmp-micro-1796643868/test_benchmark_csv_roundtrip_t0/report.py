"""Exported Gridloom analysis: region rollup"""

from __future__ import annotations

import json

import duckdb

connection = duckdb.connect(":memory:")
results = []
statement_1 = "SELECT region, count(*) AS n FROM (VALUES ('North'), ('East'), ('South'), ('north')) AS t(region) GROUP BY region ORDER BY region"
cursor_1 = connection.execute(statement_1)
columns_1 = [str(item[0]) for item in cursor_1.description or []]
rows_1 = [dict(zip(columns_1, row, strict=False)) for row in cursor_1.fetchall()]
results.append({"statement": statement_1, "columns": columns_1, "rows": rows_1})

print("RESULT_JSON=" + json.dumps(results, ensure_ascii=False, sort_keys=True, default=str))
connection.close()
