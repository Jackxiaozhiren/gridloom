from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from gridloom.config import Settings
from gridloom.server.app import create_app


@pytest.fixture()
def client(tmp_path):
    settings = Settings(llm_provider="none", data_dir=tmp_path / "data")
    return TestClient(create_app(settings))


def test_health_reports_identity_and_llm_state(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "gridloom"
    assert body["status"] == "ok"
    assert body["llm"]["provider"] == "none"
    assert "api_key" not in body["llm"]


def test_datasets_include_bundled_samples(client):
    response = client.get("/api/datasets")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()["datasets"]}
    assert {"orders", "regions", "support_tickets"} <= ids


def test_dataset_detail_has_profile_and_preview(client):
    body = client.get("/api/datasets/orders").json()
    assert body["rows"] == 30
    names = [column["name"] for column in body["columns"]]
    assert names[0] == "order_id"
    assert len(body["preview"]["rows"]) == 30
    assert body["preview"]["rows"][0]["region"] == "North"


def test_run_returns_rows_columns_and_timings(client):
    spec = {
        "steps": [
            {"op": "filter", "where": "status == 'paid'"},
            {"op": "select", "columns": ["region", "product", "quantity"]},
            {"op": "limit", "n": 5},
        ]
    }
    response = client.post("/api/run", json={"dataset": "orders", "spec": spec})
    assert response.status_code == 200
    body = response.json()
    assert body["row_count"] == 5
    assert body["input_rows"] == 30
    assert [column["name"] for column in body["columns"]] == [
        "region",
        "product",
        "quantity",
    ]
    assert len(body["steps"]) == 3
    assert body["spec"]["steps"][0]["op"] == "filter"


def test_run_accepts_join_against_samples(client):
    spec = {
        "steps": [
            {
                "op": "join",
                "right": "regions.csv",
                "left_on": "region",
                "right_on": "region",
                "how": "left",
            },
            {"op": "select", "columns": ["order_id", "manager"]},
        ]
    }
    body = client.post(
        "/api/run", json={"dataset": "orders", "spec": spec, "preview_limit": 3}
    ).json()
    assert "manager" in [column["name"] for column in body["columns"]]
    assert len(body["rows"]) == 3


def test_invalid_spec_maps_to_400_with_step(client):
    response = client.post(
        "/api/run",
        json={"dataset": "orders", "spec": {"steps": [{"op": "filter"}]}},
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "spec_error"
    assert error["step"] == 0
    assert "where" in error["message"]


def test_unknown_dataset_maps_to_400(client):
    response = client.post("/api/run", json={"dataset": "nope", "spec": {"steps": []}})
    assert response.status_code == 400
    assert "nope" in response.json()["error"]["message"]


def test_upload_run_and_delete(client):
    payload = b"region,amount\nNorth,10\nSouth,20\n"
    upload = client.post("/api/datasets", files={"file": ("mini.csv", payload, "text/csv")})
    assert upload.status_code == 201
    dataset_id = upload.json()["id"]
    assert dataset_id.startswith("upload:")
    assert upload.json()["rows"] == 2

    run = client.post(
        "/api/run",
        json={
            "dataset": dataset_id,
            "spec": {
                "steps": [
                    {
                        "op": "aggregate",
                        "group_by": ["region"],
                        "metrics": [{"name": "total", "agg": "sum", "column": "amount"}],
                    }
                ]
            },
        },
    )
    assert run.status_code == 200
    assert run.json()["row_count"] == 2

    assert client.delete(f"/api/datasets/{dataset_id}").status_code == 204
    assert client.get(f"/api/datasets/{dataset_id}").status_code == 400


def test_upload_rejects_unsupported_extension(client):
    response = client.post(
        "/api/datasets", files={"file": ("note.pdf", b"hello", "application/pdf")}
    )
    assert response.status_code == 400
    assert "unsupported dataset format" in response.json()["error"]["message"]


def test_plan_uses_deterministic_offline_mode(client):
    response = client.post("/api/plan", json={"dataset": "orders", "question": "revenue by region"})
    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["provider"] == "none"
    assert body["plan"]["nodes"][0]["op"] == "sql"
    assert body["result"]["node_order"]
