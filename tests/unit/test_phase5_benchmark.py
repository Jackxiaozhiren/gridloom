"""Phase 5 benchmark generator, offline runner and LLM resume tests."""

from __future__ import annotations

from pathlib import Path

from benchmarks.datasets.generate_tasks import CATEGORIES, generate_tasks, write_tasks
from benchmarks.run_benchmark import run_llm, run_offline


def test_generator_covers_all_categories_at_1000_scale(tmp_path: Path) -> None:
    tasks = generate_tasks(1000)
    assert len(tasks) == 1000
    assert {task["category"] for task in tasks} == set(CATEGORIES)
    assert all(task["id"] for task in tasks)
    path = write_tasks(tmp_path / "tasks.jsonl", 100)
    assert path.exists()
    assert len(path.read_text(encoding="utf-8").splitlines()) == 100


def test_offline_runner_writes_real_results(tmp_path: Path) -> None:
    task_path = write_tasks(tmp_path / "tasks.jsonl", 20)
    summary = run_offline(limit=20, output_dir=tmp_path, task_path=task_path)
    assert summary["tasks"] == 20
    assert summary["pass_rate"] > 0.8
    assert summary["guardrail_intercept_rate"] == 1.0
    assert summary["model_status"]["external_models"] == "Not executed (offline mode)"
    assert (tmp_path / "results.json").exists()
    assert "Guardrail intercept rate" in (tmp_path / "summary.md").read_text()


def test_llm_mode_resume_does_not_duplicate_records(tmp_path: Path) -> None:
    task_path = write_tasks(tmp_path / "tasks.jsonl", 2)
    first = run_llm(["openai:not-configured"], limit=2, output_dir=tmp_path, task_path=task_path)
    assert first["records"] == 2
    assert first["scored"] == 0
    second = run_llm(
        ["openai:not-configured"],
        limit=2,
        resume=True,
        output_dir=tmp_path,
        task_path=task_path,
    )
    assert second["records"] == 2
    assert (tmp_path / "llm_dataset.jsonl").exists()
