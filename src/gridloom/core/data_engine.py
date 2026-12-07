"""Local-only DuckDB data engine with Arrow interoperability.

CSV, TSV, JSON, Parquet and Excel files are loaded from the user's filesystem.
Excel is decoded locally with openpyxl/xlrd into a pandas frame, converted to an
Arrow table, and registered in DuckDB -- the DuckDB Excel extension is never
downloaded, so no network access is required.

The public surface is intentionally small:

    lake = DuckLake()
    handle = lake.register("orders.csv", "orders")
    preview = lake.preview("orders", offset=0, limit=50)
    for batch in lake.iter_batches("orders", batch_size=1000):
        ...
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pyarrow as pa

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_MAX_PREVIEW = 10_000


def quote_identifier(name: str) -> str:
    """Return a safely quoted DuckDB identifier, rejecting injection attempts."""
    if not _IDENTIFIER.match(name):
        raise ValueError(f"unsafe SQL identifier: {name!r}")
    return f'"{name}"'


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@dataclass(frozen=True)
class ColumnSchema:
    """A registered table column."""

    name: str
    dtype: str
    nullable: bool = True


@dataclass(frozen=True)
class TableHandle:
    """Metadata for one registered table."""

    name: str
    quoted_name: str
    rows: int
    columns: tuple[ColumnSchema, ...]
    source: str


@dataclass(frozen=True)
class TablePreview:
    """A bounded, paginated view over a large table."""

    columns: tuple[str, ...]
    rows: tuple[dict[str, Any], ...]
    total_rows: int
    offset: int
    limit: int


@dataclass(frozen=True)
class ColumnProfile:
    """Minimal column facts used by the profiler and the web data grid."""

    name: str
    dtype: str
    null_count: int
    distinct_count: int


class DuckLake:
    """An in-process DuckDB database with local-file loading helpers."""

    def __init__(self, database: str = ":memory:") -> None:
        self.connection: Any = duckdb.connect(database)
        self._handles: dict[str, TableHandle] = {}

    # -- registration ---------------------------------------------------
    def register(
        self,
        path: str | Path,
        name: str,
        *,
        sheet: str | int = 0,
        replace: bool = True,
    ) -> TableHandle:
        """Load a local file into a DuckDB table and return its metadata."""
        quoted = quote_identifier(name)
        source = Path(path).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(f"input file not found: {source}")
        suffix = source.suffix.lower()
        clause = "CREATE OR REPLACE TABLE" if replace else "CREATE TABLE"

        if suffix in {".csv", ".tsv", ".json"}:
            delimiter = "\t" if suffix == ".tsv" else ","
            if suffix == ".json":
                reader = f"read_json_auto({_quote_literal(str(source))})"
            else:
                reader = (
                    f"read_csv_auto({_quote_literal(str(source))}, "
                    f"delim={_quote_literal(delimiter)}, header=true)"
                )
            self.connection.execute(f"{clause} {quoted} AS SELECT * FROM {reader}")
            origin = source.name
        elif suffix in {".parquet", ".pq"}:
            reader = f"read_parquet({_quote_literal(str(source))})"
            self.connection.execute(f"{clause} {quoted} AS SELECT * FROM {reader}")
            origin = source.name
        elif suffix in {".xlsx", ".xlsm", ".xls"}:
            arrow = self._read_excel(source, sheet)
            self.connection.register("_gridloom_stage", arrow)
            try:
                self.connection.execute(f"{clause} {quoted} AS SELECT * FROM _gridloom_stage")
            finally:
                self.connection.unregister("_gridloom_stage")
            origin = f"{source.name}#{sheet}"
        else:
            raise ValueError(
                f"unsupported input format {suffix or '(none)'}; "
                "use .csv, .tsv, .json, .parquet or .xlsx"
            )

        rows = int(self.query(f"SELECT count(*) AS n FROM {quoted}")[0]["n"])
        columns = tuple(self.schema(name))
        handle = TableHandle(
            name=name,
            quoted_name=quoted,
            rows=rows,
            columns=columns,
            source=origin,
        )
        self._handles[name] = handle
        return handle

    @staticmethod
    def _read_excel(source: Path, sheet: str | int) -> pa.Table:
        engine = "xlrd" if source.suffix.lower() == ".xls" else "openpyxl"
        frame = pd.read_excel(source, sheet_name=sheet, engine=engine)
        cleaned = frame.astype(object).where(pd.notna(frame), None)
        return pa.Table.from_pandas(cleaned, preserve_index=False)

    def load(self, path: str | Path, name: str, *, sheet: str | int = 0) -> str:
        """Backward-compatible loader returning the quoted table name."""
        return self.register(path, name, sheet=sheet).quoted_name

    # -- schema and metadata --------------------------------------------
    def schema(self, name: str) -> tuple[ColumnSchema, ...]:
        quoted = quote_identifier(name)
        description = self.query(f"DESCRIBE {quoted}")
        columns = []
        for row in description:
            columns.append(
                ColumnSchema(
                    name=str(row["column_name"]),
                    dtype=str(row["column_type"]),
                    nullable=str(row.get("null", "YES")).upper() != "NO",
                )
            )
        return tuple(columns)

    def tables(self) -> tuple[TableHandle, ...]:
        return tuple(self._handles.values())

    def handle(self, name: str) -> TableHandle:
        if name not in self._handles:
            raise KeyError(f"table {name!r} is not registered")
        return self._handles[name]

    # -- querying and previewing ----------------------------------------
    def query(self, sql: str, limit: int | None = None) -> list[dict[str, Any]]:
        """Execute one statement and return dictionaries keyed by column."""
        cursor = self.connection.execute(sql)
        columns = [str(item[0]) for item in cursor.description or []]
        rows: Any = cursor.fetchmany(limit) if limit is not None else cursor.fetchall()
        return [dict(zip(columns, row, strict=False)) for row in rows]

    def row_count(self, table: str) -> int:
        quoted = quote_identifier(table)
        rows = self.query(f"SELECT count(*) AS n FROM {quoted}")
        return int(rows[0]["n"])

    def preview(
        self,
        table: str,
        *,
        offset: int = 0,
        limit: int = 100,
        order_by: str | None = None,
    ) -> TablePreview:
        """Return a paginated preview without materialising the whole table."""
        if offset < 0:
            raise ValueError("offset must be >= 0")
        if not 1 <= limit <= _MAX_PREVIEW:
            raise ValueError(f"limit must be between 1 and {_MAX_PREVIEW}")
        quoted = quote_identifier(table)
        ordering = ""
        if order_by is not None:
            ordering = f" ORDER BY {quote_identifier(order_by)}"
        rows = self.query(f"SELECT * FROM {quoted}{ordering} LIMIT {limit} OFFSET {offset}")
        total = self._handles[table].rows if table in self._handles else self.row_count(table)
        return TablePreview(
            columns=tuple(column.name for column in self.schema(table)),
            rows=tuple(rows),
            total_rows=total,
            offset=offset,
            limit=limit,
        )

    def iter_batches(
        self, table: str, *, batch_size: int = 1_000
    ) -> Iterator[list[dict[str, Any]]]:
        """Stream a registered table in bounded batches."""
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1")
        quoted = quote_identifier(table)
        cursor = self.connection.execute(f"SELECT * FROM {quoted}")
        columns = [str(item[0]) for item in cursor.description or []]
        while True:
            batch = cursor.fetchmany(batch_size)
            if not batch:
                break
            yield [dict(zip(columns, row, strict=False)) for row in batch]

    def profile(self, table: str) -> list[ColumnProfile]:
        """Profile null and distinct counts for every column of *table*."""
        quoted = quote_identifier(table)
        description = self.query(f"DESCRIBE {quoted}")
        profiles: list[ColumnProfile] = []
        for column in description:
            name = str(column["column_name"])
            field = quote_identifier(name)
            stats = self.query(
                f"SELECT count(*) - count({field}) AS nulls, "
                f"count(DISTINCT {field}) AS distincts FROM {quoted}"
            )[0]
            profiles.append(
                ColumnProfile(
                    name=name,
                    dtype=str(column["column_type"]),
                    null_count=int(stats["nulls"]),
                    distinct_count=int(stats["distincts"]),
                )
            )
        return profiles

    def close(self) -> None:
        self.connection.close()
