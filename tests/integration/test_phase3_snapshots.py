"""Snapshot integrity tests: real generation, idempotency and SHA-256 checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from gridloom import __version__
from scripts.build_demo_snapshots import OUTPUT_DIR, build_snapshots


def _files(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(directory.glob("*.json"))}


def test_snapshot_generation_is_idempotent(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    build_snapshots(first_dir)
    build_snapshots(second_dir)

    assert _files(first_dir) == _files(second_dir)
    manifest = json.loads((first_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine_version"] == __version__
    assert manifest["reproduce_command"] == "uv run python scripts/build_demo_snapshots.py"
    assert manifest["target_coverage"] == 0.90
    assert set(manifest["parquet_files"]) == {
        "ecommerce_orders",
        "credit_default",
        "saas_retention",
    }
    assert all(entry["bytes"] < 1_000_000 for entry in manifest["parquet_files"].values())
    for name, entry in manifest["files"].items():
        payload = (first_dir / f"{name}.json").read_bytes()
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
        assert entry["bytes"] == len(payload)


def test_ecommerce_snapshot_blocks_post_outcome_leakage() -> None:
    if not OUTPUT_DIR.exists():
        return
    snapshot = json.loads((OUTPUT_DIR / "ecommerce_orders.json").read_text(encoding="utf-8"))
    warnings = snapshot["profile"]["warnings"] + snapshot["model"]["leakage_warnings"]
    assert any("status" in warning and "leakage" in warning for warning in warnings)
    assert "status_refunded" not in {
        item["feature"] for item in snapshot["model"]["global_importance"]
    }


def test_committed_snapshots_match_manifest() -> None:
    if not OUTPUT_DIR.exists():
        return
    manifest = json.loads((OUTPUT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine_version"] == __version__
    for name, entry in manifest["files"].items():
        payload = (OUTPUT_DIR / f"{name}.json").read_bytes()
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
