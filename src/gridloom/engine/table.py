"""In-memory table model with light type inference.

Rows are plain dicts keyed by column name. That trades a little memory for
readability and cheap operator implementations; see ``gridloom bench`` for the
measured cost on the reference dataset.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

_INT_RE = re.compile(r"^-?(0|[1-9]\d{0,14})$")
_DATE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}")
_FLOAT_RE = re.compile(r"^-?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?$")

MISSING = {None, ""}


def is_missing(value: Any) -> bool:
    return value is None or value == ""


def infer_scalar(text: str) -> Any:
    """Best-effort conversion of a raw CSV cell into a typed value."""
    if text is None:
        return None
    raw = text.strip()
    if raw == "":
        return None
    lowered = raw.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw) and not raw.isdigit():
        try:
            return float(raw)
        except ValueError:
            pass
    if _DATE_RE.match(raw):
        candidate = raw[:10].replace("/", "-")
        try:
            return date.fromisoformat(candidate)
        except ValueError:
            pass
    return raw


def infer_dtype(values: Iterable[Any]) -> str:
    seen: set[str] = set()
    for value in values:
        if is_missing(value):
            continue
        if isinstance(value, bool):
            seen.add("bool")
        elif isinstance(value, int):
            seen.add("int")
        elif isinstance(value, float):
            seen.add("float")
        elif isinstance(value, (date, datetime)):
            seen.add("date")
        else:
            seen.add("text")
        if "text" in seen and len(seen) > 1:
            return "mixed"
    if not seen:
        return "empty"
    if seen == {"int"}:
        return "int"
    if seen <= {"int", "float"}:
        return "float"
    if len(seen) == 1:
        return next(iter(seen))
    return "mixed"


def json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return value


@dataclass
class Table:
    """A columnar-friendly table: an ordered schema plus row dicts."""

    columns: list[str]
    rows: list[dict[str, Any]]
    dtypes: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.dtypes:
            self.dtypes = {
                name: infer_dtype(row.get(name) for row in self.rows) for name in self.columns
            }
        self._fill_missing()

    def _fill_missing(self) -> None:
        """Guarantee every row exposes every column (missing -> None)."""
        columns = self.columns
        for row in self.rows:
            if len(row) == len(columns):
                continue
            for name in columns:
                row.setdefault(name, None)

    # -- basics ---------------------------------------------------------
    def __len__(self) -> int:
        return len(self.rows)

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def is_empty(self) -> bool:
        return not self.rows

    def copy(self) -> Table:
        return Table(
            columns=list(self.columns),
            rows=[dict(row) for row in self.rows],
            dtypes=dict(self.dtypes),
        )

    def with_columns(
        self,
        columns: Sequence[str],
        rows: list[dict[str, Any]],
    ) -> Table:
        return Table(columns=list(columns), rows=rows)

    # -- conversion -----------------------------------------------------
    def records(self, limit: int | None = None) -> list[dict[str, Any]]:
        rows = self.rows if limit is None else self.rows[:limit]
        return [{name: json_value(row.get(name)) for name in self.columns} for row in rows]

    def to_dicts(self) -> list[dict[str, Any]]:
        return [{name: row.get(name) for name in self.columns} for row in self.rows]

    def column(self, name: str) -> list[Any]:
        if name not in self.columns:
            raise KeyError(name)
        return [row.get(name) for row in self.rows]

    def require(self, names: Iterable[str], where: str = "operation") -> None:
        missing = [name for name in names if name not in self.columns]
        if missing:
            raise KeyError(
                f"{where} references unknown column(s) {', '.join(missing)}; "
                f"available: {', '.join(self.columns)}"
            )

    # -- introspection --------------------------------------------------
    def profile(self) -> list[dict[str, Any]]:
        out = []
        for name in self.columns:
            values = self.column(name)
            nulls = sum(1 for value in values if is_missing(value))
            try:
                distinct = len({value for value in values if not is_missing(value)})
            except TypeError:
                distinct = None
            out.append(
                {
                    "name": name,
                    "dtype": self.dtypes.get(name, infer_dtype(values)),
                    "nulls": nulls,
                    "distinct": distinct,
                }
            )
        return out


def from_records(
    records: Iterable[Mapping[str, Any]],
    columns: Sequence[str] | None = None,
) -> Table:
    """Build a Table from a list of mappings, preserving first-seen column order."""
    rows: list[dict[str, Any]] = []
    order: list[str] = list(columns or [])
    seen = set(order)
    for record in records:
        row = dict(record)
        for key in row:
            if key not in seen:
                seen.add(key)
                order.append(key)
        rows.append(row)
    if not order:
        return Table(columns=[], rows=[], dtypes={})
    return Table(columns=order, rows=rows)


def from_rows(rows: list[Sequence[Any]], columns: Sequence[str]) -> Table:
    names = list(columns)
    records = []
    for row in rows:
        padded = list(row) + [None] * (len(names) - len(row))
        records.append(dict(zip(names, padded, strict=False)))
    return Table(columns=names, rows=records)
