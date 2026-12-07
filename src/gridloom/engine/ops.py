"""Table operators.

Each operator is a pure function ``(table, step, ctx) -> table``. Validation of
spec shape happens in :mod:`gridloom.engine.spec`; operators still check
semantic preconditions (unknown columns, bad aggregate names) so they remain
safe when called directly from Python.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Sequence
from datetime import date
from functools import cmp_to_key
from typing import Any

from ..errors import SpecError
from .expr import compile_expression, to_number, to_text
from .table import Table, infer_dtype, is_missing

AGGREGATES = (
    "sum",
    "avg",
    "min",
    "max",
    "median",
    "std",
    "count",
    "count_distinct",
    "first",
    "last",
)

JOIN_HOWS = ("inner", "left", "right", "full")


TableLoader = Callable[[str], Table]


class RunContext:
    """Everything an operator needs beyond the table itself."""

    def __init__(self, load: TableLoader, strict: bool = False) -> None:
        self.load = load
        self.strict = strict

    def read_side(self, path: str) -> Table:
        if not path:
            raise SpecError("join requires a non-empty 'right' path")
        return self.load(path)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _require_columns(table: Table, columns: Sequence[str], where: str) -> None:
    missing = [name for name in columns if name not in table.columns]
    if missing:
        raise SpecError(
            f"{where} references unknown column(s) {', '.join(missing)}; "
            f"available: {', '.join(table.columns)}"
        )


def _rebuild(table: Table, columns: list[str], rows: list[dict[str, Any]]) -> Table:
    dtypes = {name: infer_dtype(row.get(name) for row in rows) for name in columns}
    return Table(columns=columns, rows=rows, dtypes=dtypes)


def _numeric(values: Sequence[Any]) -> list[int | float]:
    out: list[int | float] = []
    for value in values:
        number = to_number(value)
        if number is not None:
            out.append(number)
    return out


def _aggregate(agg: str, values: Sequence[Any], row_count: int) -> Any:
    if agg == "count":
        if not values:
            return row_count
        return sum(1 for value in values if not is_missing(value))
    if agg == "count_distinct":
        return len({value for value in values if not is_missing(value)})
    present = [value for value in values if not is_missing(value)]
    if not present:
        return None
    if agg in {"sum", "avg", "median", "std"}:
        numbers = _numeric(present)
        if not numbers:
            return None
        if agg == "sum":
            total = sum(numbers)
            return int(total) if float(total).is_integer() else total
        if agg == "avg":
            return sum(numbers) / len(numbers)
        if agg == "median":
            return statistics.median(numbers)
        return statistics.stdev(numbers) if len(numbers) > 1 else 0.0
    if agg == "min":
        return _extreme(present, smallest=True)
    if agg == "max":
        return _extreme(present, smallest=False)
    if agg == "first":
        return present[0]
    if agg == "last":
        return present[-1]
    raise SpecError(f"unsupported aggregate {agg!r}; supported: {', '.join(AGGREGATES)}")


def _extreme(values: Sequence[Any], smallest: bool) -> Any:
    numbers = _numeric(values)
    if len(numbers) == len(values):
        return min(numbers) if smallest else max(numbers)
    comparison = [value for value in values if isinstance(value, (str, date))]
    if len(comparison) == len(values):
        return min(comparison) if smallest else max(comparison)
    return None


def _group_key(value: Any) -> Any:
    """Make unhashable cell values (rare) usable as grouping keys."""
    try:
        hash(value)
    except TypeError:
        return str(value)
    return value


def _label(value: Any) -> str:
    text = to_text(value)
    return "(blank)" if text is None else text


# --------------------------------------------------------------------------
# operators
# --------------------------------------------------------------------------
def op_filter(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    where = step["where"]
    expression = compile_expression(where, table.columns, strict=ctx.strict)
    rows = [row for row in table.rows if bool(expression.evaluate(row))]
    return _rebuild(table, list(table.columns), rows)


def op_select(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    columns = list(step["columns"])
    _require_columns(table, columns, "select")
    rows = [{name: row.get(name) for name in columns} for row in table.rows]
    return _rebuild(table, columns, rows)


def op_drop(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    drop = set(step["columns"])
    _require_columns(table, list(drop), "drop")
    columns = [name for name in table.columns if name not in drop]
    if not columns:
        raise SpecError("drop would remove every column; use 'select' to choose columns")
    rows = [{name: row.get(name) for name in columns} for row in table.rows]
    return _rebuild(table, columns, rows)


def op_rename(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    mapping: dict[str, str] = dict(step["columns"])
    _require_columns(table, list(mapping), "rename")
    columns = [mapping.get(name, name) for name in table.columns]
    if len(set(columns)) != len(columns):
        raise SpecError("rename would produce duplicate column names")
    rows = []
    for row in table.rows:
        rows.append({mapping.get(name, name): value for name, value in row.items()})
    return _rebuild(table, columns, rows)


def op_derive(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    name = step["name"]
    if not isinstance(name, str) or not name.strip():
        raise SpecError("derive requires a non-empty 'name'")
    if name in table.columns:
        columns = list(table.columns)
    else:
        columns = [*table.columns, name]
    expression = compile_expression(step["expr"], table.columns, strict=ctx.strict)
    rows = []
    for row in table.rows:
        record = dict(row)
        record[name] = expression.evaluate(record)
        rows.append(record)
    return _rebuild(table, columns, rows)


def op_aggregate(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    group_by: list[str] = list(step.get("group_by") or [])
    _require_columns(table, group_by, "aggregate.group_by")
    metrics = step["metrics"]
    out_columns = list(group_by)
    specs = []
    for metric in metrics:
        agg = metric["agg"]
        if agg not in AGGREGATES:
            raise SpecError(f"unsupported aggregate {agg!r}; supported: {', '.join(AGGREGATES)}")
        column = metric.get("column")
        if agg == "count" and column is None:
            name = metric.get("name") or "count"
        else:
            if column is None:
                raise SpecError(f"aggregate {agg!r} requires a 'column'")
            _require_columns(table, [column], f"aggregate {agg}")
            name = metric.get("name") or f"{agg}_{column}"
        if name in out_columns:
            raise SpecError(f"duplicate output column {name!r} in aggregate")
        out_columns.append(name)
        specs.append((name, agg, column))

    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in table.rows:
        key = tuple(_group_key(row.get(name)) for name in group_by)
        groups.setdefault(key, []).append(row)

    rows = []
    for key, members in groups.items():
        record: dict[str, Any] = dict(zip(group_by, key, strict=False))
        for name, agg, column in specs:
            values = [row.get(column) for row in members] if column else []
            record[name] = _aggregate(agg, values, len(members))
        rows.append(record)
    return _rebuild(table, out_columns, rows)


def op_sort(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    by = step["by"] if isinstance(step["by"], list) else [step["by"]]
    _require_columns(table, by, "sort")
    desc = step.get("desc", False)
    flags = desc if isinstance(desc, list) else [desc] * len(by)
    if len(flags) != len(by):
        raise SpecError("sort 'desc' must be a boolean or match the length of 'by'")

    def compare(left: dict[str, Any], right: dict[str, Any]) -> int:
        for name, descending in zip(by, flags, strict=False):
            a, b = left.get(name), right.get(name)
            a_missing, b_missing = is_missing(a), is_missing(b)
            if a_missing and b_missing:
                continue
            if a_missing:
                return 1
            if b_missing:
                return -1
            if a == b:
                continue
            if a is None or b is None:
                continue
            try:
                outcome = -1 if a < b else 1
            except TypeError:
                a_text, b_text = str(a), str(b)
                outcome = -1 if a_text < b_text else 1
            return -outcome if descending else outcome
        return 0

    rows = sorted(table.rows, key=cmp_to_key(compare))
    return _rebuild(table, list(table.columns), rows)


def op_limit(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    count = step["n"]
    if count < 0:
        raise SpecError("limit requires n >= 0")
    return _rebuild(table, list(table.columns), table.rows[:count])


def op_offset(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    count = step["n"]
    if count < 0:
        raise SpecError("offset requires n >= 0")
    return _rebuild(table, list(table.columns), table.rows[count:])


def op_distinct(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    columns = list(step.get("columns") or table.columns)
    _require_columns(table, columns, "distinct")
    seen: set[tuple[Any, ...]] = set()
    rows = []
    for row in table.rows:
        key = tuple(_group_key(row.get(name)) for name in columns)
        if key in seen:
            continue
        seen.add(key)
        rows.append(dict(row))
    return _rebuild(table, list(table.columns), rows)


def op_join(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    how = step.get("how", "left")
    if how not in JOIN_HOWS:
        raise SpecError(f"join 'how' must be one of {', '.join(JOIN_HOWS)}")
    left_on = step["left_on"] if isinstance(step["left_on"], list) else [step["left_on"]]
    right = ctx.read_side(step["right"])
    right_on = step["right_on"] if isinstance(step["right_on"], list) else [step["right_on"]]
    if len(left_on) != len(right_on):
        raise SpecError("join 'left_on' and 'right_on' must have the same length")
    _require_columns(table, left_on, "join.left_on")
    _require_columns(right, right_on, "join.right_on")

    suffix = step.get("suffix", "_right")
    carried: list[tuple[str, str]] = []
    for name in right.columns:
        if name in right_on and name in left_on:
            continue
        target = f"{name}{suffix}" if name in table.columns else name
        if target in table.columns:
            raise SpecError(f"join column {target!r} already exists; change the 'suffix'")
        carried.append((name, target))

    index: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in right.rows:
        key = tuple(_group_key(row.get(name)) for name in right_on)
        index.setdefault(key, []).append(row)

    columns = [*table.columns, *(target for _, target in carried)]
    rows: list[dict[str, Any]] = []
    matched_keys: set[tuple[Any, ...]] = set()

    def merge(left_row: dict[str, Any], right_row: dict[str, Any]) -> dict[str, Any]:
        record = dict(left_row)
        for source, target in carried:
            record[target] = right_row.get(source)
        return record

    for left_row in table.rows:
        key = tuple(_group_key(left_row.get(name)) for name in left_on)
        matches = index.get(key)
        if matches:
            matched_keys.add(key)
            for right_row in matches:
                rows.append(merge(left_row, right_row))
        elif how in {"left", "full"}:
            blank = {target: None for _, target in carried}
            record = dict(left_row)
            record.update(blank)
            rows.append(record)

    if how in {"right", "full"}:
        blank_left = {name: None for name in table.columns}
        for key, right_rows in index.items():
            if key in matched_keys:
                continue
            for right_row in right_rows:
                record = merge(blank_left, right_row)
                for left_name, right_name in zip(left_on, right_on, strict=False):
                    if record.get(left_name) is None:
                        record[left_name] = right_row.get(right_name)
                rows.append(record)

    return _rebuild(table, columns, rows)


def op_pivot(table: Table, step: dict[str, Any], ctx: RunContext) -> Table:
    index = step["index"] if isinstance(step["index"], list) else [step["index"]]
    _require_columns(table, index, "pivot.index")
    key_name = step["columns"]
    value_name = step["values"]
    _require_columns(table, [key_name, value_name], "pivot")
    agg = step.get("agg", "sum")
    if agg not in AGGREGATES:
        raise SpecError(f"unsupported aggregate {agg!r}; supported: {', '.join(AGGREGATES)}")
    fill = step.get("fill")

    labels: list[str] = []
    bucket: dict[tuple[Any, ...], dict[str, list[Any]]] = {}
    row_order: list[tuple[Any, ...]] = []
    for row in table.rows:
        index_key = tuple(_group_key(row.get(name)) for name in index)
        label = _label(row.get(key_name))
        if index_key not in bucket:
            bucket[index_key] = {}
            row_order.append(index_key)
        cell = bucket[index_key].setdefault(label, [])
        cell.append(row.get(value_name))
        if label not in labels:
            labels.append(label)

    columns = [*index, *sorted(labels)]
    rows: list[dict[str, Any]] = []
    for index_key in row_order:
        record: dict[str, Any] = dict(zip(index, index_key, strict=False))
        for label in sorted(labels):
            values = bucket[index_key].get(label, [])
            value = _aggregate(agg, values, len(values)) if values else fill
            record[label] = value
        rows.append(record)
    return _rebuild(table, columns, rows)


OPERATORS: dict[str, Any] = {
    "filter": op_filter,
    "select": op_select,
    "drop": op_drop,
    "rename": op_rename,
    "derive": op_derive,
    "aggregate": op_aggregate,
    "sort": op_sort,
    "limit": op_limit,
    "offset": op_offset,
    "distinct": op_distinct,
    "join": op_join,
    "pivot": op_pivot,
}

__all__ = [
    "AGGREGATES",
    "JOIN_HOWS",
    "OPERATORS",
    "RunContext",
    "op_aggregate",
    "op_derive",
    "op_distinct",
    "op_drop",
    "op_filter",
    "op_join",
    "op_limit",
    "op_offset",
    "op_pivot",
    "op_rename",
    "op_select",
    "op_sort",
]
