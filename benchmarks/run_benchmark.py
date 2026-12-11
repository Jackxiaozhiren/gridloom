"""Gridloom benchmark runner: 1,000 deterministic tasks, offline and LLM modes.

Offline results are computed by the real engine. External models that were not
executed are labelled ``Not executed (offline mode)``; no score is fabricated.
LLM mode writes one JSONL record per task/model immediately and supports
``--resume`` by skipping already completed ``(task_id, model)`` pairs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from benchmarks.datasets.generate_tasks import TASK_PATH, load_tasks
from benchmarks.graders import (
    score_coverage,
    score_profile_warnings,
    score_significance,
    score_top_feature,
    score_warning,
    sql_result_equal,
)
from gridloom.agent.llm_client import HttpLLMClient, redact
from gridloom.config import load_settings
from gridloom.core.sql_guardrail import (
    audit_join,
    check_small_groups,
    check_survivor_bias,
    detect_simpson_paradox,
    inspect_sql,
)
from gridloom.stats import compare_two_samples, fit_model, forecast, profile_records

RESULTS_DIR = Path("benchmarks/results")
DATASET_DIR = Path(__file__).parent / "datasets"


def _execute_sql(rows: list[dict[str, Any]], sql: str) -> list[dict[str, Any]]:
    connection = duckdb.connect(":memory:")
    try:
        connection.register("data", pa.Table.from_pylist(rows))
        cursor = connection.execute(sql)
        columns = [str(item[0]) for item in cursor.description or []]
        return [dict(zip(columns, row, strict=False)) for row in cursor.fetchall()]
    finally:
        connection.close()


def _check_sql(task: dict[str, Any]) -> tuple[bool, str]:
    payload = task["payload"]
    actual = _execute_sql(payload["rows"], payload["sql"])
    expected = task["expected"]["rows"]
    passed = sql_result_equal(actual, expected)
    return passed, f"rows={len(actual)} expected={len(expected)}"


def _check_guardrail(task: dict[str, Any]) -> tuple[bool, str]:
    category = task["category"]
    payload = task["payload"]
    expected = task["expected"]
    if category == "guardrail_join":
        report = audit_join(payload["sql"], payload["rows_before"], payload["rows_after"])
        yielded = any("join inflated" in warning for warning in report.warnings)
        passed = (
            score_warning(yielded, expected["warning"]) == 1.0
            and report.allowed == expected["allowed"]
        )
        return passed, f"join_count={report.join_count} warning={yielded}"
    if category == "guardrail_simpson":
        warning = detect_simpson_paradox(payload["overall_effect"], payload["group_effects"])
        yielded = warning is not None
        return score_warning(yielded, expected["warning"]) == 1.0, str(warning or "no warning")
    if category == "guardrail_survivor":
        warning = check_survivor_bias(payload["rows_before"], payload["rows_after"])
        yielded = warning is not None
        return score_warning(yielded, expected["warning"]) == 1.0, str(warning or "no warning")
    warnings = check_small_groups(payload["group_sizes"])
    yielded = bool(warnings)
    return score_warning(
        yielded, expected["warning"]
    ) == 1.0, "small group warning" if yielded else "adequate"


def _check_hypothesis(task: dict[str, Any]) -> tuple[bool, str]:
    payload = task["payload"]
    result = compare_two_samples(payload["left"], payload["right"], payload["alpha"])
    score = score_significance(result.p_value, task["expected"]["significant"], payload["alpha"])
    return score == 1.0, f"{result.name} p={result.p_value:.4g} effect={result.effect_size:.3f}"


def _check_shap(task: dict[str, Any]) -> tuple[bool, str]:
    model = fit_model(task["payload"]["rows"], "target", max_shap_rows=20)
    top = model.global_importance[0].feature
    errors = [
        abs(model.base_value + sum(row) - raw)
        for row, raw in zip(model.shap_values, model.raw_predictions, strict=False)
    ]
    leakage = any("identifier" in warning for warning in model.leakage_warnings)
    passed = (
        score_top_feature(top, task["expected"]["top_feature"]) == 1.0
        and max(errors) < 1e-4
        and leakage == task["expected"]["leakage_warning"]
    )
    return passed, f"top={top} max_error={max(errors):.2e} leakage={leakage}"


def _check_forecast(task: dict[str, Any]) -> tuple[bool, str]:
    payload = task["payload"]
    result = forecast(
        payload["series"], season_length=payload["season_length"], coverage=payload["coverage"]
    )
    score = score_coverage(result.empirical_coverage, task["expected"]["min_coverage"])
    return score == 1.0, (
        f"model={result.selected_model} coverage={result.empirical_coverage:.3f} "
        f"width={result.mean_interval_width:.3f}"
    )


def _check_profile(task: dict[str, Any]) -> tuple[bool, str]:
    result = profile_records(task["payload"]["rows"])
    score = score_profile_warnings(result.warnings, task["expected"]["warnings"])
    return score == 1.0, f"warnings={list(result.warnings)[:3]}"


CHECKERS = {
    "sql_aggregate": _check_sql,
    "sql_clean": _check_sql,
    "guardrail_join": _check_guardrail,
    "guardrail_simpson": _check_guardrail,
    "guardrail_survivor": _check_guardrail,
    "guardrail_small": _check_guardrail,
    "hypothesis": _check_hypothesis,
    "leakage_shap": _check_shap,
    "forecast": _check_forecast,
    "profiling": _check_profile,
}


def _summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        by_category[str(record["category"])].append(record)
    categories = {}
    for name, items in sorted(by_category.items()):
        passed = sum(1 for item in items if item["passed"])
        categories[name] = {
            "tasks": len(items),
            "passed": passed,
            "pass_rate": round(passed / len(items), 4) if items else 0.0,
            "avg_latency_ms": round(sum(item["latency_ms"] for item in items) / len(items), 3),
        }
    total_passed = sum(1 for record in records if record["passed"])
    guardrail_tasks = [
        record for record in records if str(record["category"]).startswith("guardrail_")
    ]
    guardrail_passed = sum(1 for record in guardrail_tasks if record["passed"])
    return {
        "tasks": len(records),
        "passed": total_passed,
        "pass_rate": round(total_passed / len(records), 4) if records else 0.0,
        "guardrail_tasks": len(guardrail_tasks),
        "guardrail_intercept_rate": (
            round(guardrail_passed / len(guardrail_tasks), 4) if guardrail_tasks else 0.0
        ),
        "total_latency_ms": round(sum(record["latency_ms"] for record in records), 1),
        "categories": categories,
    }


def _write_markdown(summary: dict[str, Any], path: Path, mode: str) -> None:
    lines = [
        f"# Gridloom benchmark · {mode}",
        "",
        f"- Tasks: {summary['tasks']}",
        f"- Passed: {summary['passed']} ({summary['pass_rate']:.2%})",
        f"- Guardrail intercept rate: {summary['guardrail_intercept_rate']:.2%}",
        f"- Total latency: {summary['total_latency_ms']:.0f} ms",
        "",
        "| Category | Tasks | Passed | Pass rate | Avg ms |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, item in summary["categories"].items():
        lines.append(
            f"| {name} | {item['tasks']} | {item['passed']} | "
            f"{item['pass_rate']:.2%} | {item['avg_latency_ms']:.1f} |"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_offline(
    limit: int | None = None,
    *,
    output_dir: Path = RESULTS_DIR,
    task_path: Path = TASK_PATH,
) -> dict[str, Any]:
    tasks = load_tasks(task_path, limit)
    records: list[dict[str, Any]] = []
    for task in tasks:
        started = time.perf_counter()
        try:
            passed, detail = CHECKERS[task["category"]](task)
        except Exception as exc:  # noqa: BLE001 - failures are benchmark evidence
            passed, detail = False, f"{type(exc).__name__}: {exc}"
        records.append(
            {
                "id": task["id"],
                "category": task["category"],
                "passed": bool(passed),
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                "detail": detail,
            }
        )
    summary = _summary(records)
    summary["mode"] = "offline"
    summary["dataset_sha256"] = hashlib.sha256(task_path.read_bytes()).hexdigest()
    summary["model_status"] = {
        "external_models": "Not executed (offline mode)",
        "scores": {},
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "results.json").write_text(
        json.dumps({"summary": summary, "records": records}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    _write_markdown(summary, output_dir / "summary.md", "offline")
    return summary


def _llm_record_key(task_id: str, model: str) -> str:
    return f"{task_id}::{model}"


def _read_llm_records(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def run_llm(
    models: list[str],
    limit: int | None = None,
    *,
    resume: bool = False,
    output_dir: Path = RESULTS_DIR,
    task_path: Path = TASK_PATH,
) -> dict[str, Any]:
    tasks = load_tasks(task_path, limit)
    output_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = output_dir / "llm_runs.jsonl"
    existing = _read_llm_records(jsonl_path) if resume else []
    done = {_llm_record_key(str(item["task_id"]), str(item["model"])) for item in existing}
    settings = load_settings()
    records: list[dict[str, Any]] = list(existing)

    for model_spec in models:
        provider, _, model = model_spec.partition(":")
        if not model:
            provider, model = "openai", model_spec
        client = HttpLLMClient(
            provider=provider,
            model=model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            timeout=settings.llm_timeout,
        )
        for task in tasks:
            key = _llm_record_key(str(task["id"]), model_spec)
            if key in done:
                continue
            started = time.perf_counter()
            generated = ""
            error: str | None = None
            if not settings.llm_ready and provider != "ollama":
                error = "provider not configured; no score recorded"
            else:
                try:
                    generated = client.complete(str(task["prompt"]))
                except Exception as exc:  # noqa: BLE001 - recorded as a real failure
                    error = redact(str(exc), settings.llm_api_key)
            guardrails: list[str] = []
            score: float | None = None
            if generated:
                try:
                    payload = json.loads(generated)
                    sql = payload.get("sql") if isinstance(payload, dict) else None
                except json.JSONDecodeError:
                    sql = None
                if isinstance(sql, str):
                    report = inspect_sql(sql)
                    guardrails = list(report.warnings)
                    if task["category"] in {"sql_aggregate", "sql_clean"} and report.allowed:
                        actual = _execute_sql(task["payload"]["rows"], sql)
                        score = 1.0 if sql_result_equal(actual, task["expected"]["rows"]) else 0.0
            record = {
                "task_id": task["id"],
                "category": task["category"],
                "model": model_spec,
                "prompt": task["prompt"],
                "generated": generated,
                "healing_rounds": 0,
                "guardrail_warnings": guardrails,
                "score": score,
                "latency_ms": round((time.perf_counter() - started) * 1000, 3),
                "error": error,
            }
            records.append(record)
            with jsonl_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            done.add(key)

    dataset_path = output_dir / "llm_dataset.jsonl"
    dataset_path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in records)
        + ("\n" if records else ""),
        encoding="utf-8",
    )
    summary = {
        "mode": "llm",
        "tasks": len(tasks),
        "models": models,
        "records": len(records),
        "scored": sum(1 for item in records if item.get("score") is not None),
        "jsonl": str(jsonl_path),
        "hf_dataset": str(dataset_path),
    }
    (output_dir / "llm_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def print_offline_summary(summary: dict[str, Any]) -> None:
    print(
        f"offline tasks={summary['tasks']} passed={summary['passed']} "
        f"pass_rate={summary['pass_rate']:.2%} "
        f"guardrail_intercept={summary['guardrail_intercept_rate']:.2%} "
        f"latency={summary['total_latency_ms']:.0f}ms"
    )
    print(f"{'category':<24} {'tasks':>6} {'passed':>7} {'rate':>8} {'avg_ms':>9}")
    for name, item in summary["categories"].items():
        print(
            f"{name:<24} {item['tasks']:>6} {item['passed']:>7} "
            f"{item['pass_rate']:>8.2%} {item['avg_latency_ms']:>9.1f}"
        )
    print("external models: Not executed (offline mode)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Gridloom benchmark runner")
    parser.add_argument("--mode", choices=["offline", "llm"], default="offline")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--models", default="", help="comma-separated provider:model list")
    parser.add_argument("--output", type=Path, default=RESULTS_DIR)
    parser.add_argument("--tasks", type=Path, default=TASK_PATH)
    parser.add_argument("--list", action="store_true", help="print the dataset manifest")
    parser.add_argument("--self-check", action="store_true", help="run guardrail self-checks")
    args = parser.parse_args()
    if args.list:
        entries = []
        for path in sorted(DATASET_DIR.glob("*.csv")):
            payload = path.read_bytes()
            entries.append(
                {
                    "name": path.stem,
                    "file": path.name,
                    "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            )
        print(json.dumps({"datasets": entries, "seeded": True}, indent=2))
        return
    if args.self_check:
        checks = []
        for sql, expected in (
            ("SELECT count(*) FROM orders", True),
            ("DROP TABLE orders", False),
            ("DELETE FROM orders WHERE region = 'West'", False),
        ):
            report = inspect_sql(sql)
            checks.append({"sql": sql, "passed": report.allowed == expected})
        print(
            json.dumps(
                {"checks": checks, "passed": all(item["passed"] for item in checks)}, indent=2
            )
        )
        return
    if args.mode == "offline":
        print_offline_summary(run_offline(args.limit, output_dir=args.output, task_path=args.tasks))
    else:
        models = [item.strip() for item in args.models.split(",") if item.strip()]
        if not models:
            parser.error("--mode llm requires --models provider:model")
        print(
            json.dumps(
                run_llm(
                    models,
                    args.limit,
                    resume=args.resume,
                    output_dir=args.output,
                    task_path=args.tasks,
                ),
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
