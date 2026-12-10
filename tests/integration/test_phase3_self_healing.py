"""Phase 3 closed-loop self-healing tests with no network access."""

from __future__ import annotations

from pathlib import Path

from gridloom.agent import heal
from gridloom.core import DuckLake, inspect_sql, run_python
from gridloom.errors import LLMError


class StubClient:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_sql_error_self_healing_with_real_duckdb(tmp_path: Path) -> None:
    source = tmp_path / "orders.csv"
    source.write_text("region,amount\nNorth,10\nSouth,20\n", encoding="utf-8")
    lake = DuckLake()
    try:
        lake.register(source, "orders")

        def validator(sql: str) -> None:
            report = inspect_sql(sql)
            if not report.allowed:
                raise ValueError("; ".join(report.issues))
            lake.query(sql)

        broken = "SELECT missing_column FROM orders"
        patch = '{"code": "SELECT region FROM orders LIMIT 1"}'
        client = StubClient([patch])
        result = heal(broken, "", client, validator=validator)

        assert result.ok is True
        assert result.attempts == 1
        assert result.code == "SELECT region FROM orders LIMIT 1"
        assert "missing_column" in result.audit[0].traceback
        assert "TRACEBACK" in client.prompts[0]
    finally:
        lake.close()


def test_python_sandbox_error_self_healing_with_real_traceback() -> None:
    def validator(code: str) -> None:
        outcome = run_python(code)
        if not outcome.ok:
            raise RuntimeError(outcome.exception or outcome.stderr)

    client = StubClient(['{"code": "print(6 * 7)"}'])
    result = heal("raise ValueError('bad value')", "", client, validator=validator)
    assert result.ok is True
    assert result.attempts == 1
    assert "ValueError" in result.audit[0].error
    assert "print" in result.code


def test_three_rounds_exhausted_preserves_original_state() -> None:
    def validator(code: str) -> None:
        raise LLMError(f"still broken: {code}")

    client = StubClient(['{"code": "SELECT 1"}', '{"code": "SELECT 2"}', '{"code": "SELECT 3"}'])
    broken = "SELECT broken"
    result = heal(broken, "", client, validator=validator)

    assert result.ok is False
    assert result.attempts == 3
    assert result.original_code == broken
    assert result.code == "SELECT 3"
    assert len(result.audit) == 4  # initial failure + three repair rounds
    assert "exhausted" in result.reason
    assert len(client.prompts) == 3
