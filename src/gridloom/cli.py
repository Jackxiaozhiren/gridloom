"""Command line interface: ``gridloom serve``, ``gridloom run``, ``gridloom bench``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import __version__
from .bench import format_bench, run_bench
from .config import DEFAULT_PORTS, ENV_PREFIX, Settings, load_settings
from .core import ExportBundle, write_report
from .engine.pipeline import RunResult, execute
from .errors import GridloomError
from .io import to_markdown, write_table
from .stats import compare_two_samples, fit_model, forecast, profile_records

EXIT_ERROR = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gridloom",
        description="Local-first workbench for tabular data: run reproducible specs, "
        "inspect results, benchmark the engine.",
    )
    parser.add_argument("--version", action="version", version=f"gridloom {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="command")

    serve = sub.add_parser("serve", help="start the HTTP API (default port 8000)")
    serve.add_argument("--host", default=None, help="bind address (default 127.0.0.1)")
    serve.add_argument(
        "--port", type=int, default=None, help=f"port (default {DEFAULT_PORTS['api']})"
    )
    serve.add_argument("--reload", action="store_true", help="reload on code changes")

    run = sub.add_parser("run", help="run a pipeline spec against a dataset")
    run.add_argument("spec", help="path to a JSON spec, or - for stdin")
    run.add_argument("--input", default=None, help="input file (overrides spec source)")
    run.add_argument("--output", default=None, help="write results to this path")
    run.add_argument(
        "--format",
        default=None,
        choices=["csv", "json", "jsonl", "md", "markdown"],
        help="output format (default from --output suffix, else csv)",
    )
    run.add_argument(
        "--head", type=int, default=20, help="rows to print when no --output (default 20)"
    )
    run.add_argument("--json", action="store_true", help="print JSON instead of a table")
    run.add_argument("--stats", action="store_true", help="print per-step timings to stderr")
    run.add_argument(
        "--strict",
        action="store_true",
        help="fail on arithmetic/type errors instead of yielding null",
    )
    run.add_argument("--max-rows", type=int, default=None, help="refuse inputs larger than this")
    run.add_argument(
        "--report",
        choices=["py", "ipynb", "html"],
        help="also export a standalone report in this format",
    )
    run.add_argument("--title", default="Gridloom report", help="report title")
    run.add_argument(
        "--analysis",
        choices=["profile", "hypothesis", "forecast", "model"],
        help="run one real statistical analysis before exporting",
    )
    run.add_argument("--target", help="target/value column for --analysis")
    run.add_argument("--group", help="group column for hypothesis analysis")

    bench = sub.add_parser("bench", help="run the 1,000-task benchmark or performance suites")
    bench.add_argument(
        "--mode",
        choices=["offline", "llm", "perf"],
        default="offline",
        help="offline deterministic baseline, LLM batch mode, or perf suites",
    )
    bench.add_argument("--limit", type=int, default=None, help="run only the first N tasks")
    bench.add_argument("--resume", action="store_true", help="resume LLM JSONL runs")
    bench.add_argument("--models", default="", help="provider:model list for --mode llm")
    bench.add_argument("--output", type=Path, default=Path("benchmarks/results"))
    bench.add_argument("--rows", type=int, default=50_000, help="perf mode synthetic dataset size")
    bench.add_argument(
        "--repeat", type=int, default=3, help="timed repetitions per suite (default 3)"
    )
    bench.add_argument("--warmup", type=int, default=1, help="untimed warmup runs (default 1)")
    bench.add_argument("--suite", default=None, help="run a single suite by name")
    bench.add_argument("--json", action="store_true", help="print machine-readable JSON")

    config = sub.add_parser("config", help="show resolved GRIDLOOM_* settings")
    config.add_argument("--json", action="store_true", help="print JSON")
    return parser


def _settings_for(args: argparse.Namespace) -> Settings:
    settings = load_settings()
    updates: dict[str, Any] = {}
    if getattr(args, "host", None):
        updates["host"] = args.host
    if getattr(args, "port", None):
        updates["port"] = args.port
    return replace(settings, **updates) if updates else settings


def _read_spec(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    target = Path(path).expanduser()
    if not target.exists():
        raise GridloomError(f"spec file not found: {target}")
    return target.read_text(encoding="utf-8")


def _print_stats(result: RunResult) -> None:
    print("step  op          rows    ms", file=sys.stderr)
    for timing in result.timings:
        print(
            f"{timing.index + 1:>4}  {timing.op:<10} {timing.rows_out:>6}  {timing.ms:>6.1f}",
            file=sys.stderr,
        )
    print(
        f"total {result.row_count} rows in {result.elapsed_ms:.1f} ms "
        f"(input {result.input_rows} rows)",
        file=sys.stderr,
    )


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def _statements_from_rows(table: Any, limit: int = 20) -> list[str]:
    columns = list(table.columns)
    records = table.rows[:limit]
    if not columns or not records:
        return ["SELECT 1 AS status"]
    names = ", ".join(f'"{name}"' for name in columns)
    tuples = ",\n".join(
        "(" + ", ".join(_sql_literal(row.get(name)) for name in columns) + ")" for row in records
    )
    return [
        f"CREATE TABLE result AS SELECT * FROM (VALUES\n{tuples}\n) AS t({names})",
        "SELECT * FROM result",
    ]


def _run_analysis(args: argparse.Namespace, table: Any) -> dict[str, Any]:
    columns = {name: [row.get(name) for row in table.rows] for name in table.columns}
    if args.analysis == "profile":
        return profile_records(columns).as_dict()
    if args.analysis == "hypothesis":
        if not args.target or not args.group:
            raise GridloomError("--analysis hypothesis needs --target and --group")
        groups: dict[str, list[float]] = {}
        for row in table.rows:
            value = row.get(args.target)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                groups.setdefault(str(row.get(args.group)), []).append(float(value))
        if len(groups) != 2:
            raise GridloomError("hypothesis analysis needs exactly two groups")
        pair = list(groups.values())
        result = compare_two_samples(pair[0], pair[1])
        return {
            "name": result.name,
            "p_value": result.p_value,
            "effect_size": result.effect_size,
            "ci": [result.ci_low, result.ci_high],
        }
    if not args.target:
        raise GridloomError(f"--analysis {args.analysis} needs --target")
    values = [value for value in columns[args.target] if isinstance(value, (int, float))]
    if not values:
        raise GridloomError(f"column {args.target!r} has no numeric values")
    if args.analysis == "forecast":
        outcome = forecast([float(value) for value in values])
        return {
            "selected_model": outcome.selected_model,
            "scores": outcome.score_table(),
            "coverage": outcome.empirical_coverage,
        }
    return fit_model(columns, args.target).as_dict()


def _cmd_run(args: argparse.Namespace) -> int:
    raw = _read_spec(args.spec)
    base_dir = Path.cwd() if args.spec == "-" else Path(args.spec).expanduser().resolve().parent
    result = execute(
        raw,
        input_path=args.input,
        base_dir=base_dir,
        max_rows=args.max_rows,
        strict=args.strict,
    )

    report_suffixes = {".py", ".ipynb", ".html"}
    is_report_output = (
        args.report and Path(args.output).suffix.lower() in report_suffixes
        if args.output
        else False
    )
    if args.output and not is_report_output:
        path = write_table(result.table, args.output, args.format)
        print(f"wrote {result.row_count} rows to {path}")
    elif args.json:
        print(
            json.dumps(
                {
                    "columns": [
                        {"name": profile["name"], "dtype": profile["dtype"]}
                        for profile in result.table.profile()
                    ],
                    "rows": result.table.records(args.head),
                    "row_count": result.row_count,
                    "input_rows": result.input_rows,
                    "elapsed_ms": round(result.elapsed_ms, 3),
                    "steps": [timing.as_dict() for timing in result.timings],
                    "warnings": result.warnings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(to_markdown(result.table, limit=args.head))
        print(f"\n{result.row_count} rows · {result.elapsed_ms:.1f} ms")
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)

    if args.analysis:
        print(json.dumps(_run_analysis(args, result.table), ensure_ascii=False, indent=2))

    if args.report:
        suffix = Path(args.output).suffix.lower() if args.output else ""
        target = (
            Path(args.output)
            if suffix in {".py", ".ipynb", ".html"}
            else Path.cwd() / f"gridloom-report.{args.report}"
        )
        bundle = ExportBundle(
            title=args.title,
            statements=tuple(_statements_from_rows(result.table)),
            audit_log=(
                f"input rows: {result.input_rows}",
                f"output rows: {result.row_count}",
                f"steps: {', '.join(timing.op for timing in result.timings)}",
            ),
        )
        written = write_report(target, bundle)
        print(f"wrote report to {written}")

    if args.stats:
        _print_stats(result)
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    settings = _settings_for(args)
    print(f"gridloom api listening on http://{settings.host}:{settings.port} (docs at /docs)")
    if settings.llm_ready:
        print(f"llm: {settings.llm_provider}/{settings.llm_model}")
    else:
        print(
            f"llm: deterministic offline mode ({ENV_PREFIX}LLM_PROVIDER=none); "
            "set a provider to enable model-driven planning"
        )
    if args.reload:
        os.environ[ENV_PREFIX + "HOST"] = settings.host
        os.environ[ENV_PREFIX + "PORT"] = str(settings.port)
        uvicorn.run(
            "gridloom.server.app:app",
            host=settings.host,
            port=settings.port,
            reload=True,
            log_level="info",
        )
    else:
        from .server.app import create_app

        uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    if args.mode in {"offline", "llm"}:
        from benchmarks.run_benchmark import print_offline_summary, run_llm, run_offline

        if args.mode == "offline":
            summary = run_offline(args.limit, output_dir=args.output)
            print_offline_summary(summary)
            return 0
        models = [item.strip() for item in args.models.split(",") if item.strip()]
        if not models:
            raise GridloomError("--mode llm requires --models provider:model")
        run_llm(
            models,
            args.limit,
            resume=args.resume,
            output_dir=args.output,
        )
        return 0
    try:
        payload = run_bench(
            rows=args.rows,
            repeat=args.repeat,
            warmup=args.warmup,
            only=args.suite,
        )
    except ValueError as exc:
        raise GridloomError(str(exc)) from exc
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(format_bench(payload))
    return 0 if payload["ok"] else 1


def _cmd_config(args: argparse.Namespace) -> int:
    settings = load_settings()
    payload = {
        "env_prefix": ENV_PREFIX,
        "host": settings.host,
        "port": settings.port,
        "data_dir": str(settings.data_dir),
        "max_upload_mb": settings.max_upload_mb,
        "cors_origins": list(settings.cors_origins),
        "llm": settings.public(),
        "llm_base_url": settings.llm_base_url,
        "ollama_host": settings.ollama_host,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print(f"env prefix      {ENV_PREFIX}*")
    print(f"bind            {settings.host}:{settings.port}")
    print(f"data dir        {settings.data_dir}")
    print(f"max upload      {settings.max_upload_mb} MB")
    print(f"cors origins    {', '.join(settings.cors_origins)}")
    print(f"llm provider    {settings.llm_provider}")
    print(f"llm model       {settings.llm_model}")
    print(f"api key         {'set' if settings.llm_api_key else 'unset'}")
    print(f"llm ready       {settings.llm_ready}")
    return 0


COMMANDS = {
    "run": _cmd_run,
    "serve": _cmd_serve,
    "bench": _cmd_bench,
    "config": _cmd_config,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    handler = COMMANDS[args.command]
    try:
        return handler(args)
    except GridloomError as exc:
        print(f"gridloom: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover - interactive escape hatch
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
