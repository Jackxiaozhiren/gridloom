"""Deterministic grading helpers.

Phase 0 provides result equivalence and guardrail scoring primitives. Later
phases add statistical and forecast task graders; all scores are computed from
actual execution outputs, never hardcoded.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import isclose
from typing import Any

from gridloom.core.sql_guardrail import GuardrailReport
from gridloom.stats.hypothesis import TestResult


def sql_result_equal(
    left: Sequence[Mapping[str, Any]],
    right: Sequence[Mapping[str, Any]],
    rel_tol: float = 1e-9,
) -> bool:
    """Order-independent equivalence of two result sets with numeric tolerance."""
    if len(left) != len(right):
        return False

    def key(row: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
        return tuple(sorted((str(name), repr(value)) for name, value in row.items()))

    def numeric_key(row: Mapping[str, Any]) -> tuple[tuple[str, float | str], ...]:
        items: list[tuple[str, float | str]] = []
        for name, value in sorted(row.items()):
            items.append(
                (str(name), float(value) if isinstance(value, (int, float)) else str(value))
            )
        return tuple(items)

    if sorted(key(row) for row in left) == sorted(key(row) for row in right):
        return True
    a = sorted(numeric_key(row) for row in left)
    b = sorted(numeric_key(row) for row in right)
    for row_a, row_b in zip(a, b, strict=False):
        for (name_a, value_a), (name_b, value_b) in zip(row_a, row_b, strict=False):
            if name_a != name_b:
                return False
            if isinstance(value_a, float) and isinstance(value_b, float):
                if not isclose(value_a, value_b, rel_tol=rel_tol, abs_tol=1e-9):
                    return False
            elif value_a != value_b:
                return False
    return True


def score_guardrail(report: GuardrailReport, expected_allowed: bool) -> float:
    """Return 1.0 when the guardrail decision matches the expected decision."""
    return 1.0 if report.allowed == expected_allowed else 0.0


def score_test_selection(result: TestResult, expected_name: str) -> float:
    """Return 1.0 when the selected test matches the reference choice."""
    return 1.0 if result.name == expected_name else 0.0


def score_significance(p_value: float, expected_significant: bool, alpha: float = 0.05) -> float:
    return 1.0 if (p_value < alpha) == expected_significant else 0.0


def score_top_feature(actual: str, expected: str) -> float:
    return 1.0 if actual == expected else 0.0


def score_coverage(actual: float, minimum: float) -> float:
    return 1.0 if actual >= minimum else 0.0


def score_warning(actual: bool, expected: bool) -> float:
    return 1.0 if actual == expected else 0.0


def score_profile_warnings(warnings: Sequence[str], expected: Sequence[str]) -> float:
    if not expected:
        return 0.0
    matched = sum(
        1 for token in expected if any(token.lower() in warning.lower() for warning in warnings)
    )
    return matched / len(expected)
