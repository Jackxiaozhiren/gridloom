"""Phase 3 unit tests for LLM clients and strict DAG planning."""

from __future__ import annotations

import json

import httpx
import pytest

from gridloom.agent import (
    DeterministicLLMClient,
    HttpLLMClient,
    client_from_settings,
    plan,
    plan_from_json,
)
from gridloom.config import Settings
from gridloom.errors import LLMError


class StubClient:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def complete(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self.replies.pop(0)


def test_zero_llm_mode_is_deterministic_and_offline() -> None:
    client = client_from_settings(Settings(llm_provider="none"))
    assert isinstance(client, DeterministicLLMClient)
    first = client.complete("revenue by region")
    second = client.complete("revenue by region")
    assert first == second
    payload = json.loads(first)
    assert payload["nodes"][0]["op"] == "sql"


def test_http_client_repr_and_errors_never_leak_api_key() -> None:
    secret = "TOP-SECRET-KEY-123"
    client = HttpLLMClient(
        provider="openai",
        model="gpt-test",
        api_key=secret,
        base_url="https://example.test/v1",
        http_client=httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(400, text=f"bad key {secret}")
            )
        ),
    )
    assert secret not in repr(client)
    assert secret not in str(client)
    with pytest.raises(LLMError) as excinfo:
        client.complete("Return a DAG")
    assert secret not in str(excinfo.value)
    assert "[REDACTED]" in str(excinfo.value)


@pytest.mark.parametrize(
    ("provider", "payload", "expected"),
    [
        (
            "openai",
            {"choices": [{"message": {"content": '{"ok": true}'}}]},
            '{"ok": true}',
        ),
        (
            "anthropic",
            {"content": [{"text": '{"ok": true}'}]},
            '{"ok": true}',
        ),
        (
            "gemini",
            {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
            '{"ok": true}',
        ),
    ],
)
def test_http_client_parses_all_provider_shapes(provider, payload, expected) -> None:
    base = {
        "openai": "https://example.test/v1",
        "anthropic": "https://example.test/v1",
        "gemini": "https://example.test/v1beta",
    }[provider]
    client = HttpLLMClient(
        provider=provider,
        model="test-model",
        api_key="key",
        base_url=base,
        http_client=httpx.Client(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        ),
    )
    assert client.complete("hello") == expected


def test_planner_accepts_only_typed_dag_documents() -> None:
    document = {
        "nodes": [
            {"id": "sql", "op": "sql", "kind": "aggregate", "sql": "SELECT 1 AS value"},
            {
                "id": "forecast",
                "op": "forecast",
                "target": "value",
                "season_length": 12,
                "coverage": 0.9,
            },
        ],
        "edges": [{"source": "sql", "target": "forecast"}],
        "rationale": "test plan",
    }
    dag = plan_from_json(document)
    assert dag.topo_order() == ("sql", "forecast")
    assert dag.node("sql").code == "SELECT 1 AS value"
    assert dag.node("forecast").params["coverage"] == 0.9

    with pytest.raises(LLMError):
        plan_from_json("this is free text, not JSON")
    with pytest.raises(LLMError):
        plan_from_json({"nodes": [{"id": "x", "op": "shell", "code": "rm -rf /"}]})
    with pytest.raises(ValueError, match="cycle"):
        plan_from_json(
            {
                "nodes": [
                    {"id": "a", "op": "sql", "kind": "clean", "sql": "SELECT 1"},
                    {"id": "b", "op": "model", "target": "y"},
                ],
                "edges": [
                    {"source": "a", "target": "b"},
                    {"source": "b", "target": "a"},
                ],
            }
        )


def test_plan_repairs_one_invalid_response() -> None:
    valid = json.dumps(
        {
            "nodes": [
                {
                    "id": "model",
                    "op": "model",
                    "target": "churn",
                    "task": "binary",
                }
            ],
            "edges": [],
        }
    )
    client = StubClient(["not json", valid])
    result = plan("build a churn model", client, provider="stub")
    assert result.dag.node_ids() == ("model",)
    assert result.provider == "stub"
    assert len(client.prompts) == 2
