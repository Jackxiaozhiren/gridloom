from __future__ import annotations

import pytest

from gridloom.engine.ops import RunContext
from gridloom.engine.table import from_records
from gridloom.errors import SpecError

ORDERS = [
    {"region": "North", "channel": "Direct", "amount": 100.0, "qty": 2, "status": "paid"},
    {"region": "North", "channel": "Online", "amount": 50.0, "qty": 1, "status": "pending"},
    {"region": "South", "channel": "Direct", "amount": None, "qty": 3, "status": "paid"},
    {"region": "South", "channel": "Online", "amount": 25.0, "qty": 1, "status": "refunded"},
    {"region": "West", "channel": "Direct", "amount": 200.0, "qty": 4, "status": "paid"},
]


def table():
    return from_records(ORDERS)


def ctx(loader=None):
    return RunContext(load=loader or (lambda path: from_records([])), strict=False)


def test_filter_drops_falsy_and_null_rows():
    result = table()
    from gridloom.engine.ops import op_filter

    filtered = op_filter(result, {"op": "filter", "where": "amount > 60"}, ctx())
    assert len(filtered) == 2
    null_rows = op_filter(result, {"op": "filter", "where": "amount"}, ctx())
    assert len(null_rows) == 4


def test_select_drop_rename():
    from gridloom.engine.ops import op_drop, op_rename, op_select

    selected = op_select(table(), {"columns": ["region", "amount"]}, ctx())
    assert selected.columns == ["region", "amount"]
    dropped = op_drop(table(), {"columns": ["qty", "status"]}, ctx())
    assert dropped.columns == ["region", "channel", "amount"]
    renamed = op_rename(table(), {"columns": {"amount": "revenue"}}, ctx())
    assert "revenue" in renamed.columns and "amount" not in renamed.columns
    assert renamed.rows[0]["revenue"] == 100.0


def test_derive_appends_and_overwrites():
    from gridloom.engine.ops import op_derive

    derived = op_derive(table(), {"op": "derive", "name": "total", "expr": "amount * qty"}, ctx())
    assert derived.columns[-1] == "total"
    assert derived.rows[0]["total"] == 200.0
    overwritten = op_derive(
        table(), {"op": "derive", "name": "amount", "expr": "coalesce(amount, 0)"}, ctx()
    )
    assert overwritten.rows[2]["amount"] == 0
    assert overwritten.columns.count("amount") == 1


def test_aggregate_ignores_nulls_but_counts_rows():
    from gridloom.engine.ops import op_aggregate

    result = op_aggregate(
        table(),
        {
            "op": "aggregate",
            "group_by": ["region"],
            "metrics": [
                {"name": "revenue", "agg": "sum", "column": "amount"},
                {"name": "orders", "agg": "count"},
                {"name": "priced", "agg": "count", "column": "amount"},
                {"name": "avg", "agg": "avg", "column": "amount"},
            ],
        },
        ctx(),
    )
    rows = {row["region"]: row for row in result.rows}
    assert rows["South"]["revenue"] == 25.0
    assert rows["South"]["orders"] == 2
    assert rows["South"]["priced"] == 1
    assert rows["North"]["avg"] == 75.0
    assert result.columns == ["region", "revenue", "orders", "priced", "avg"]


def test_aggregate_without_grouping_returns_one_row():
    from gridloom.engine.ops import op_aggregate

    result = op_aggregate(
        table(),
        {"metrics": [{"name": "rows", "agg": "count"}]},
        ctx(),
    )
    assert len(result) == 1 and result.rows[0]["rows"] == 5


def test_sort_puts_nulls_last_in_both_directions():
    from gridloom.engine.ops import op_sort

    asc = op_sort(table(), {"by": "amount"}, ctx())
    assert asc.rows[-1]["amount"] is None
    desc = op_sort(table(), {"by": "amount", "desc": True}, ctx())
    assert desc.rows[0]["amount"] == 200.0
    assert desc.rows[-1]["amount"] is None


def test_limit_offset_distinct():
    from gridloom.engine.ops import op_distinct, op_limit, op_offset

    assert len(op_limit(table(), {"n": 2}, ctx())) == 2
    assert op_offset(table(), {"n": 3}, ctx()).rows[0]["region"] == "South"
    distinct = op_distinct(table(), {"columns": ["region"]}, ctx())
    assert [row["region"] for row in distinct.rows] == ["North", "South", "West"]


def test_join_left_inner_and_suffix():
    from gridloom.engine.ops import op_join

    regions = from_records(
        [
            {"region": "North", "manager": "Ada", "amount": 1},
            {"region": "South", "manager": "Bo", "amount": 2},
        ]
    )
    left = op_join(
        table(),
        {
            "op": "join",
            "right": "regions",
            "left_on": "region",
            "right_on": "region",
            "how": "left",
        },
        ctx(lambda path: regions),
    )
    assert len(left) == 5
    assert "manager" in left.columns
    assert "amount_right" in left.columns
    west = [row for row in left.rows if row["region"] == "West"][0]
    assert west["manager"] is None

    inner = op_join(
        table(),
        {
            "op": "join",
            "right": "regions",
            "left_on": "region",
            "right_on": "region",
            "how": "inner",
        },
        ctx(lambda path: regions),
    )
    assert len(inner) == 4


def test_join_right_and_full_keep_unmatched_side():
    from gridloom.engine.ops import op_join

    regions = from_records(
        [
            {"region": "North", "manager": "Ada"},
            {"region": "Central", "manager": "Cy"},
        ]
    )
    right = op_join(
        table(),
        {
            "op": "join",
            "right": "regions",
            "left_on": "region",
            "right_on": "region",
            "how": "right",
        },
        ctx(lambda path: regions),
    )
    assert [row["region"] for row in right.rows] == ["North", "North", "Central"]
    assert len(right) == 3
    full = op_join(
        table(),
        {
            "op": "join",
            "right": "regions",
            "left_on": "region",
            "right_on": "region",
            "how": "full",
        },
        ctx(lambda path: regions),
    )
    assert any(row["region"] == "Central" for row in full.rows)
    assert len(full) == 6


def test_pivot_wide_shape_and_fill():
    from gridloom.engine.ops import op_pivot

    result = op_pivot(
        table(),
        {
            "op": "pivot",
            "index": ["region"],
            "columns": "status",
            "values": "amount",
            "agg": "sum",
            "fill": 0,
        },
        ctx(),
    )
    assert result.columns == ["region", "paid", "pending", "refunded"]
    west = [row for row in result.rows if row["region"] == "West"][0]
    assert west["paid"] == 200.0
    assert west["pending"] == 0


def test_operator_errors_are_spec_errors():
    from gridloom.engine.ops import op_aggregate, op_select

    with pytest.raises(SpecError):
        op_select(table(), {"columns": ["nope"]}, ctx())
    with pytest.raises(SpecError):
        op_aggregate(table(), {"metrics": [{"agg": "nope", "column": "amount"}]}, ctx())
