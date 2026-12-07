"""Automatic data health checks over a DuckLake table."""

from __future__ import annotations

from dataclasses import dataclass

from ..core.data_engine import ColumnProfile, DuckLake


@dataclass(frozen=True)
class DatasetProfile:
    rows: int
    columns: tuple[ColumnProfile, ...]
    warnings: tuple[str, ...]


def profile_table(session: DuckLake, table: str, missing_limit: float = 0.20) -> DatasetProfile:
    """Count rows and flag high-missingness or high-cardinality columns."""
    rows = session.row_count(table)
    columns = tuple(session.profile(table))
    warnings: list[str] = []
    for column in columns:
        ratio = column.null_count / rows if rows else 0.0
        if ratio > missing_limit:
            warnings.append(f"{column.name}: {ratio:.1%} missing values")
        if rows and column.distinct_count == rows and rows > 20:
            warnings.append(f"{column.name}: unique per row (possible identifier or leakage)")
    return DatasetProfile(rows=rows, columns=columns, warnings=tuple(warnings))
