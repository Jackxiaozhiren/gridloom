from __future__ import annotations

from datetime import date

import pytest

from gridloom.engine.expr import compile_expression
from gridloom.errors import ExpressionError


def evaluate(source: str, row: dict, strict: bool = False):
    return compile_expression(source, row.keys(), strict=strict).evaluate(row)


def test_arithmetic_precedence_and_types():
    row = {"quantity": 3, "unit_price": 2.5}
    assert evaluate("quantity * unit_price", row) == 7.5
    assert evaluate("(quantity + 1) * 2", row) == 8
    assert evaluate("quantity // 2", row) == 1
    assert evaluate("quantity % 2", row) == 1
    assert evaluate("-quantity + 1", row) == -2


def test_comparisons_and_boolean_logic():
    row = {"status": "paid", "amount": 120}
    assert evaluate("status == 'paid' and amount > 100", row) is True
    assert evaluate("status == 'paid' and amount > 500", row) is False
    assert evaluate("not (amount < 100)", row) is True
    assert evaluate("status in ['paid', 'pending']", row) is True
    assert evaluate("status not in ['refunded']", row) is True
    assert evaluate("'paid' if amount else 'other'", row) == "paid"


def test_null_propagation_is_lenient_by_default():
    row = {"amount": None}
    assert evaluate("amount + 1", row) is None
    assert evaluate("amount > 1", row) is None
    assert evaluate("amount is null", row) is True


def test_strict_mode_surfaces_type_errors():
    with pytest.raises(ExpressionError):
        evaluate("amount + 1", {"amount": "not a number"}, strict=True)
    assert evaluate("amount + 1", {"amount": "not a number"}) is None


def test_string_and_null_helpers():
    row = {"name": "  Ada Lovelace ", "region": None}
    assert evaluate("upper(strip(name))", row) == "ADA LOVELACE"
    assert evaluate("substr(strip(name), 0, 3)", row) == "Ada"
    assert evaluate("contains(name, 'Love')", row) is True
    assert evaluate("coalesce(region, 'unknown')", row) == "unknown"
    assert evaluate("is_null(region)", row) is True
    assert evaluate("concat('a', '-', region)", row) == "a-"
    assert evaluate("len(strip(name))", row) == 12


def test_numeric_helpers_and_dates():
    row = {"raw": "12.7", "when": "2026-03-04"}
    assert evaluate("int(raw)", row) == 12
    assert evaluate("float(raw)", row) == 12.7
    assert evaluate("round(raw, 1)", row) == 12.7
    assert evaluate("abs(0 - int(raw))", row) == 12
    assert evaluate("year(when)", row) == 2026
    assert evaluate("month(when)", row) == 3
    assert evaluate("date_diff(when, '2026-03-01')", row) == 3
    assert evaluate("year(when) == 2026", row) is True


def test_date_columns_pass_through():
    row = {"when": date(2026, 1, 9)}
    assert evaluate("month(when)", row) == 1


@pytest.mark.parametrize(
    "source",
    [
        "a.__class__",
        "a[0]",
        "(lambda: 1)()",
        "__import__('os')",
        "open('secrets')",
        "[x for x in range(3)]",
        "f'{a}'",
        "a @ b",
        "a & b",
    ],
)
def test_unsafe_or_unknown_constructs_are_rejected(source):
    with pytest.raises(ExpressionError):
        compile_expression(source, ["a", "b"])


def test_exponent_bounds():
    assert evaluate("2 ** 3", {}) == 8
    with pytest.raises(ExpressionError):
        compile_expression("2 ** 64", [])
    with pytest.raises(ExpressionError):
        compile_expression("2 ** n", ["n"])


def test_keyword_arguments_and_unknown_columns():
    with pytest.raises(ExpressionError):
        compile_expression("round(a, ndigits=2)", ["a"])
    with pytest.raises(ExpressionError) as excinfo:
        compile_expression("revenue * 1.2", ["amount"])
    assert "revenue" in str(excinfo.value)
    assert "amount" in str(excinfo.value)


def test_empty_and_oversized_expressions():
    with pytest.raises(ExpressionError):
        compile_expression("   ", [])
    with pytest.raises(ExpressionError):
        compile_expression("a" * 600, ["a"])


def test_compiled_expressions_are_cached_and_reusable():
    first = compile_expression("amount * 2", ["amount"])
    second = compile_expression("amount * 2", ["amount"])
    assert first is second
    assert first.evaluate({"amount": 2}) == 4
