"""Exported Gridloom analysis: regional totals"""

from __future__ import annotations

import json

import duckdb

connection = duckdb.connect(":memory:")
# AUDIT: loaded 3 rows
# AUDIT: grouped by region
results = []
statement_1 = "CREATE TABLE t AS SELECT * FROM (VALUES ('North', 10), ('South', 20), ('North', 30)) AS v(region, amount)"
cursor_1 = connection.execute(statement_1)
columns_1 = [str(item[0]) for item in cursor_1.description or []]
rows_1 = [dict(zip(columns_1, row, strict=False)) for row in cursor_1.fetchall()]
results.append({"statement": statement_1, "columns": columns_1, "rows": rows_1})

statement_2 = 'SELECT region, sum(amount) AS total, count(*) AS n FROM t GROUP BY region ORDER BY region'
cursor_2 = connection.execute(statement_2)
columns_2 = [str(item[0]) for item in cursor_2.description or []]
rows_2 = [dict(zip(columns_2, row, strict=False)) for row in cursor_2.fetchall()]
results.append({"statement": statement_2, "columns": columns_2, "rows": rows_2})

print("RESULT_JSON=" + json.dumps(results, ensure_ascii=False, sort_keys=True, default=str))
connection.close()
