from __future__ import annotations

import json

import pytest

from gridloom.cli import main


def write_spec(tmp_path, steps, source="orders.csv"):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({"source": source, "steps": steps}), encoding="utf-8")
    return spec


def test_run_prints_markdown_preview(tmp_path, capsys):
    spec = write_spec(tmp_path, [{"op": "limit", "n": 2}])
    code = main(["run", str(spec)])
    out = capsys.readouterr().out
    assert code == 0
    assert "| order_id |" in out
    assert "2 rows" in out


def test_run_json_output_is_machine_readable(tmp_path, capsys):
    spec = write_spec(tmp_path, [{"op": "select", "columns": ["region"]}, {"op": "distinct"}])
    main(["run", str(spec), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["row_count"] == 4
    assert payload["columns"][0]["name"] == "region"
    assert "steps" in payload


def test_run_writes_output_file(tmp_path, capsys):
    spec = write_spec(tmp_path, [{"op": "limit", "n": 3}])
    target = tmp_path / "out.csv"
    code = main(["run", str(spec), "--output", str(target), "--stats"])
    assert code == 0
    assert target.exists()
    assert len(target.read_text(encoding="utf-8").strip().splitlines()) == 4
    assert "wrote 3 rows" in capsys.readouterr().out


def test_run_reports_missing_spec_file(tmp_path, capsys):
    code = main(["run", str(tmp_path / "absent.json")])
    assert code == 2
    assert "not found" in capsys.readouterr().err


def test_run_reports_spec_errors_with_step(tmp_path, capsys):
    spec = write_spec(tmp_path, [{"op": "filter", "where": "nope > 1"}])
    code = main(["run", str(spec)])
    assert code == 2
    assert "step 1" in capsys.readouterr().err


def test_bench_runs_a_small_suite(capsys):
    code = main(["bench", "--mode", "perf", "--rows", "300", "--repeat", "1", "--warmup", "0"])
    out = capsys.readouterr().out
    assert code == 0
    assert "ingest" in out and "pivot" in out


def test_config_shows_env_prefix(capsys):
    code = main(["config", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["env_prefix"] == "GRIDLOOM_"
    assert payload["port"] == 8000


def test_version_flag_exits_cleanly(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert "gridloom" in capsys.readouterr().out


def test_run_exports_offline_report_and_analysis(tmp_path, capsys):
    spec = write_spec(tmp_path, [{"op": "limit", "n": 3}])
    report = tmp_path / "report.html"
    code = main(
        [
            "run",
            str(spec),
            "--report",
            "html",
            "--output",
            str(report),
            "--analysis",
            "profile",
            "--title",
            "CLI report",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert report.exists()
    text = report.read_text(encoding="utf-8")
    assert "CLI report" in text
    assert "input rows: 30" in text
    assert '"rows": 3' in out


def test_bench_offline_limit(tmp_path, capsys):
    code = main(["bench", "--mode", "offline", "--limit", "3", "--output", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "offline tasks=3" in out
    assert (tmp_path / "results.json").exists()
    assert (tmp_path / "summary.md").exists()
