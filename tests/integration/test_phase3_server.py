"""Phase 3 REST/WebSocket integration tests against the real engine."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gridloom.config import Settings
from gridloom.server.app import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(Settings(llm_provider="none", data_dir=tmp_path / "data")))


def test_health_and_bundled_dirty_datasets(client: TestClient) -> None:
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["llm"]["provider"] == "none"
    datasets = {item["id"] for item in client.get("/api/datasets").json()["datasets"]}
    assert {
        "ecommerce_orders",
        "credit_default",
        "saas_retention",
    } <= datasets


def test_profile_and_analysis_endpoints(client: TestClient) -> None:
    profile = client.get("/api/profile/ecommerce_orders").json()
    assert profile["rows"] >= 400
    assert any(column["name"] == "order_id" for column in profile["columns"])

    hypothesis = client.post(
        "/api/analysis/hypothesis",
        json={
            "dataset": "ecommerce_orders",
            "group_column": "status",
            "value_column": "unit_price",
        },
    )
    assert hypothesis.status_code == 200
    assert "omnibus" in hypothesis.json()

    forecast = client.post(
        "/api/analysis/forecast",
        json={
            "dataset": "saas_retention",
            "column": "mrr",
            "season_length": 12,
            "coverage": 0.9,
        },
    )
    assert forecast.status_code == 200
    body = forecast.json()
    assert body["scores"] and body["empirical_coverage"] > 0

    model = client.post(
        "/api/analysis/model",
        json={"dataset": "credit_default", "target": "defaulted"},
    )
    assert model.status_code == 200
    assert model.json()["task"] in {"binary", "multiclass", "regression"}


def test_dag_run_uses_content_cache(client: TestClient) -> None:
    payload = {
        "dataset": "orders",
        "dag": {
            "nodes": [
                {
                    "id": "rollup",
                    "op": "sql",
                    "kind": "aggregate",
                    "sql": "SELECT region, count(*) AS n FROM dataset GROUP BY region",
                }
            ],
            "edges": [],
        },
    }
    first = client.post("/api/dag/run", json=payload)
    assert first.status_code == 200
    assert first.json()["values"]["rollup"]
    assert any(event.get("cached") is False for event in first.json()["events"])

    second = client.post("/api/dag/run", json=payload)
    assert second.status_code == 200
    assert any(event.get("cached") is True for event in second.json()["events"])


def test_websocket_streams_node_status(client: TestClient) -> None:
    with client.websocket_connect("/api/ws/run") as socket:
        socket.send_json(
            {
                "dataset": "orders",
                "dag": {
                    "nodes": [
                        {
                            "id": "preview",
                            "op": "sql",
                            "kind": "clean",
                            "sql": "SELECT region FROM dataset LIMIT 5",
                        }
                    ],
                    "edges": [],
                },
                "heal": False,
            }
        )
        events = []
        while True:
            event = socket.receive_json()
            events.append(event)
            if event.get("event") in {"done", "failed"}:
                break

    statuses = [event["event"] for event in events]
    assert "queued" in statuses and "running" in statuses
    assert "completed" in statuses and "done" in statuses
    assert "failed" not in statuses


def test_upload_parquet_and_export_formats(client: TestClient, tmp_path: Path) -> None:
    source = tmp_path / "mini.parquet"
    pq.write_table(pa.table({"region": ["North", "South"], "amount": [1.5, 2.5]}), source)
    upload = client.post(
        "/api/datasets",
        files={"file": ("mini.parquet", source.read_bytes(), "application/octet-stream")},
    )
    assert upload.status_code == 201
    assert upload.json()["rows"] == 2

    for fmt, fragment in (
        ("py", "import duckdb"),
        ("ipynb", '"nbformat": 4'),
        ("html", "<!doctype html>"),
    ):
        response = client.post(
            "/api/export",
            json={"title": "demo", "statements": ["SELECT 1 AS value"], "format": fmt},
        )
        assert response.status_code == 200
        assert fragment in response.text
