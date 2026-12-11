"""Generate real, reproducible snapshots for the zero-backend browser demo.

Every metric is computed by the Python engine from a bundled dirty dataset. The
resulting JSON files are data-only artefacts: no model output is fabricated and
no network access is required. A manifest records SHA-256 digests, engine
version and the exact reproduction command.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from gridloom import __version__
from gridloom.engine.table import Table
from gridloom.io import load_table
from gridloom.stats import compare_groups, compare_two_samples, fit_model, forecast, profile_records

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = ROOT / "src" / "gridloom" / "data" / "samples"
OUTPUT_DIR = ROOT / "frontend" / "public-demo" / "demo" / "snapshots"
PARQUET_DIR = ROOT / "frontend" / "public-demo" / "demo"
REPRODUCE = "uv run python scripts/build_demo_snapshots.py"


@dataclass(frozen=True)
class TaskSpec:
    hypothesis: tuple[str, str]
    model: str
    forecast: str


TASKS: dict[str, TaskSpec] = {
    "ecommerce_orders": TaskSpec(("status", "unit_price"), "returned", "daily_revenue"),
    "credit_default": TaskSpec(("defaulted", "credit_score"), "defaulted", "credit_score"),
    "saas_retention": TaskSpec(("plan", "mrr"), "churned", "mrr"),
}


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _columns(table: Table) -> dict[str, list[Any]]:
    return {name: [row.get(name) for row in table.rows] for name in table.columns}


def _hypothesis(table: Table, group: str, value: str) -> dict[str, Any]:
    groups: dict[str, list[float]] = defaultdict(list)
    for row in table.rows:
        number = row.get(value)
        if isinstance(number, (int, float)) and not isinstance(number, bool):
            groups[str(row.get(group))].append(float(number))
    if len(groups) < 2:
        raise ValueError(f"{group}/{value} produced fewer than two groups")
    if len(groups) == 2:
        pair = list(groups.values())
        return {"kind": "two_sample", "result": asdict(compare_two_samples(pair[0], pair[1]))}
    outcome = compare_groups(groups)
    return {
        "kind": "multi_group",
        "result": {
            "omnibus": asdict(outcome.omnibus),
            "posthoc": [asdict(item) for item in outcome.posthoc],
        },
    }


def _daily_revenue(table: Table) -> list[float]:
    buckets: dict[date, float] = defaultdict(float)
    for row in table.rows:
        raw = row.get("order_date")
        if not raw:
            continue
        try:
            day = date.fromisoformat(str(raw)[:10])
        except ValueError:
            continue
        quantity = row.get("quantity") or 0
        price = row.get("unit_price") or 0
        if isinstance(quantity, (int, float)) and isinstance(price, (int, float)):
            buckets[day] += float(quantity) * float(price)
    if len(buckets) < 40:
        raise ValueError("not enough dated orders for a daily series")
    start, end = min(buckets), max(buckets)
    series: list[float] = []
    cursor = start
    while cursor <= end:
        series.append(buckets.get(cursor, 0.0))
        cursor += timedelta(days=1)
    return series


def _series(table: Table, spec: str) -> tuple[list[float], str]:
    if spec == "daily_revenue":
        return _daily_revenue(table), "daily revenue summed from order_date"
    values = [
        float(row[spec])
        for row in table.rows
        if isinstance(row.get(spec), (int, float)) and not isinstance(row.get(spec), bool)
    ]
    note = (
        "values in source row order; the source has no timestamp column"
        if spec == "credit_score"
        else "values in source row order"
    )
    return values, note


def build_snapshot(name: str, source: Path) -> dict[str, Any]:
    table = load_table(source)
    task = TASKS[name]
    group_column, value_column = task.hypothesis
    series, series_note = _series(table, task.forecast)
    forecast_result = forecast(series, season_length=12, coverage=0.90)
    model_result = fit_model(_columns(table), task.model, max_shap_rows=20)
    profile = profile_records(_columns(table), task.model)
    return {
        "dataset": name,
        "source_file": source.name,
        "rows": len(table),
        "profile": profile.as_dict(),
        "hypothesis": _hypothesis(table, group_column, value_column),
        "forecast": {
            "series_note": series_note,
            "series_length": len(series),
            "target_coverage": forecast_result.target_coverage,
            "result": asdict(forecast_result),
        },
        "model": model_result.as_dict(),
        "engine_version": __version__,
        "reproduce_command": REPRODUCE,
    }


def build_snapshots(out_dir: Path = OUTPUT_DIR) -> tuple[dict[str, Path], dict[str, Any]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    parquet_files: dict[str, dict[str, object]] = {}
    for name in TASKS:
        source = SAMPLE_DIR / f"{name}.csv"
        snapshot = build_snapshot(name, source)
        table = load_table(source)
        parquet_path = PARQUET_DIR / f"{name}.parquet"
        pq.write_table(pa.Table.from_pylist(table.records()), parquet_path, compression="zstd")
        parquet_files[name] = {
            "path": f"demo/{parquet_path.name}",
            "sha256": hashlib.sha256(parquet_path.read_bytes()).hexdigest(),
            "bytes": parquet_path.stat().st_size,
            "rows": len(table),
        }
        target = out_dir / f"{name}.json"
        target.write_text(
            json.dumps(
                _json_safe(snapshot), ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
            ),
            encoding="utf-8",
        )
        written[name] = target

    manifest = {
        "engine_version": __version__,
        "reproduce_command": REPRODUCE,
        "generator": "scripts/build_demo_snapshots.py",
        "target_coverage": 0.90,
        "parquet_files": parquet_files,
        "files": {
            name: {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "bytes": path.stat().st_size,
            }
            for name, path in written.items()
        },
    }
    manifest_path = out_dir / "manifest.json"
    manifest_text = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2)
    manifest_path.write_text(manifest_text, encoding="utf-8")
    if out_dir.resolve() == OUTPUT_DIR.resolve():
        (ROOT / "frontend" / "src" / "demo" / "manifest.json").write_text(
            manifest_text, encoding="utf-8"
        )
    written["manifest"] = manifest_path
    return written, manifest


def main() -> None:
    written, manifest = build_snapshots()
    for name, target in written.items():
        print(f"{name}: {target.relative_to(ROOT)} ({target.stat().st_size} bytes)")
    digest = hashlib.sha256((OUTPUT_DIR / "manifest.json").read_bytes()).hexdigest()
    print(f"manifest_sha256={digest}")
    print(f"engine_version={manifest['engine_version']}")
    for name, payload in manifest["files"].items():
        print(f"snapshot {name} sha256={payload['sha256']}")
    for name, payload in manifest["parquet_files"].items():
        print(
            f"parquet {name}: {payload['bytes']} bytes rows={payload['rows']} "
            f"sha256={payload['sha256']}"
        )

    for name in TASKS:
        payload = json.loads((OUTPUT_DIR / f"{name}.json").read_text(encoding="utf-8"))
        forecast_result = payload["forecast"]["result"]
        model = payload["model"]
        print(
            f"SUMMARY {name}: rows={payload['rows']} "
            f"profile_warnings={len(payload['profile']['warnings'])} "
            f"selected={forecast_result['selected_model']} "
            f"coverage={forecast_result['empirical_coverage']:.3f} "
            f"shap_top={model['global_importance'][0]['feature']}"
        )


if __name__ == "__main__":
    main()
