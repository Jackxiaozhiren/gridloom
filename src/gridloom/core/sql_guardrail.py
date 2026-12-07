"""Read-only SQL validation and statistics-trap detection.

sqlglot parses every agent-generated statement before execution. Hard violations
(writes, DDL, system commands, parse errors) set ``allowed=False``. Statistical
and engineering traps are returned as warnings so the caller can surface them
in the audit log without silently blocking legitimate analysis.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

import sqlglot

_FORBIDDEN = {
    "DROP",
    "DELETE",
    "UPDATE",
    "INSERT",
    "COPY",
    "ATTACH",
    "CREATE",
    "ALTER",
    "TRUNCATE",
    "COMMAND",
    "GRANT",
    "REVOKE",
}
_READ_NODES = {"SELECT", "UNION", "SUBQUERY", "WITH", "VALUES", "EXPLAIN"}


@dataclass(frozen=True)
class GuardrailReport:
    allowed: bool
    read_only: bool
    issues: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    join_count: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "read_only": self.read_only,
            "issues": list(self.issues),
            "warnings": list(self.warnings),
            "join_count": self.join_count,
        }


def inspect_sql(sql: str, dialect: str = "duckdb") -> GuardrailReport:
    """Parse SQL and report write operations plus structural warnings."""
    if not sql or not sql.strip():
        return GuardrailReport(False, False, ("SQL is empty",))
    try:
        statements = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.ParseError as exc:
        return GuardrailReport(False, False, (f"SQL parse error: {exc}",))

    issues: list[str] = []
    warnings: list[str] = []
    read_only = True
    join_count = 0
    for statement in statements:
        if statement is None:
            continue
        if type(statement).__name__.upper() not in _READ_NODES:
            read_only = False
            issues.append(f"only SELECT statements are allowed, got {type(statement).__name__}")
        for node in statement.walk():
            kind = type(node).__name__.upper()
            if kind in _FORBIDDEN:
                read_only = False
                issues.append(f"forbidden SQL operation: {kind}")
            if kind == "JOIN":
                join_count += 1
    if join_count:
        warnings.append(f"{join_count} join(s) detected; audit row counts with audit_join()")
    return GuardrailReport(
        bool(read_only and not issues),
        read_only,
        tuple(dict.fromkeys(issues)),
        tuple(dict.fromkeys(warnings)),
        join_count,
    )


def check_join_inflation(input_rows: int, output_rows: int, threshold: float = 2.0) -> str | None:
    """Warn when a join multiplies rows beyond an expected factor."""
    if input_rows <= 0:
        return None
    ratio = output_rows / input_rows
    if ratio > threshold:
        return (
            f"join inflated rows from {input_rows} to {output_rows} "
            f"({ratio:.2f}x); check join keys and de-duplicate before aggregating"
        )
    return None


def audit_join(
    sql: str,
    rows_before: int,
    rows_after: int,
    *,
    threshold: float = 2.0,
    dialect: str = "duckdb",
) -> GuardrailReport:
    """Combine SQL AST validation with a join row-inflation check."""
    report = inspect_sql(sql, dialect)
    warning = check_join_inflation(rows_before, rows_after, threshold)
    warnings = report.warnings + ((warning,) if warning else ())
    return GuardrailReport(
        report.allowed, report.read_only, report.issues, warnings, report.join_count
    )


def detect_simpson_paradox(
    overall_effect: float,
    group_effects: Mapping[str, float],
    *,
    tolerance: float = 1e-9,
) -> str | None:
    """Warn when every subgroup trend reverses the aggregate trend."""
    if not group_effects:
        return None
    if abs(overall_effect) <= tolerance:
        return None
    overall_sign = 1 if overall_effect > 0 else -1
    if all(
        abs(effect) > tolerance and (1 if effect > 0 else -1) == -overall_sign
        for effect in group_effects.values()
    ):
        names = ", ".join(sorted(group_effects))
        return (
            f"possible Simpson paradox: overall effect {overall_effect:+.4g} reverses "
            f"in every subgroup ({names}); segment the analysis before reporting"
        )
    return None


def check_small_groups(group_sizes: Iterable[int], minimum: int = 30) -> tuple[str, ...]:
    """Report groups too small for reliable parametric inference."""
    sizes = tuple(group_sizes)
    small = [size for size in sizes if size < minimum]
    if not small:
        return ()
    return (
        f"{len(small)} of {len(sizes)} group(s) have fewer than {minimum} "
        "observations; prefer non-parametric tests and report effect sizes",
    )


def check_missing_fraction(rows_before: int, rows_after: int, limit: float = 0.20) -> str | None:
    """Report survivor-bias risk when filtering drops too much data."""
    if rows_before <= 0:
        return None
    dropped = (rows_before - rows_after) / rows_before
    if dropped > limit:
        return (
            f"{dropped:.1%} of rows were removed by filters; "
            "survivor bias may invalidate comparisons"
        )
    return None


check_survivor_bias = check_missing_fraction


@dataclass(frozen=True)
class AuditObservations:
    """Execution-time facts used by :func:`audit_execution`."""

    rows_before: int | None = None
    rows_after: int | None = None
    join_rows_before: int | None = None
    join_rows_after: int | None = None
    overall_effect: float | None = None
    group_effects: Mapping[str, float] = field(default_factory=dict)
    group_sizes: Sequence[int] = ()
    min_group_size: int = 30
    missing_limit: float = 0.20
    inflation_threshold: float = 2.0


def audit_execution(
    sql: str, observations: AuditObservations, *, dialect: str = "duckdb"
) -> GuardrailReport:
    """Run all four engineering/statistical guardrails over one execution."""
    report = inspect_sql(sql, dialect)
    warnings: list[str] = list(report.warnings)

    if observations.join_rows_before is not None and observations.join_rows_after is not None:
        warning = check_join_inflation(
            observations.join_rows_before,
            observations.join_rows_after,
            observations.inflation_threshold,
        )
        if warning:
            warnings.append(warning)

    if observations.overall_effect is not None and observations.group_effects:
        warning = detect_simpson_paradox(observations.overall_effect, observations.group_effects)
        if warning:
            warnings.append(warning)

    if observations.rows_before is not None and observations.rows_after is not None:
        warning = check_missing_fraction(
            observations.rows_before,
            observations.rows_after,
            observations.missing_limit,
        )
        if warning:
            warnings.append(warning)

    warnings.extend(check_small_groups(observations.group_sizes, observations.min_group_size))

    return GuardrailReport(
        report.allowed,
        report.read_only,
        report.issues,
        tuple(dict.fromkeys(warnings)),
        report.join_count,
    )
