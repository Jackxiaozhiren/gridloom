"""Pipeline execution: source resolution, operator sequencing, timing."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import DataError, SpecError
from ..io import load_table, resolve_sample
from .ops import OPERATORS, RunContext
from .spec import PipelineSpec, parse_spec
from .table import Table

TableSource = Callable[[str], Table]


@dataclass(frozen=True)
class StepTiming:
    index: int
    op: str
    rows_out: int
    ms: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "op": self.op,
            "rows_out": self.rows_out,
            "ms": round(self.ms, 3),
        }


@dataclass
class RunResult:
    table: Table
    spec: PipelineSpec
    timings: list[StepTiming] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    input_rows: int = 0
    elapsed_ms: float = 0.0

    @property
    def row_count(self) -> int:
        return len(self.table)

    def summary(self) -> dict[str, Any]:
        return {
            "rows": self.row_count,
            "input_rows": self.input_rows,
            "columns": list(self.table.columns),
            "steps": [timing.as_dict() for timing in self.timings],
            "warnings": list(self.warnings),
            "elapsed_ms": round(self.elapsed_ms, 3),
        }


def _empty_loader(path: str) -> Table:
    raise SpecError(f"join source {path!r} cannot be resolved in this context")


def run_pipeline(
    table: Table,
    spec: PipelineSpec,
    *,
    load: TableSource | None = None,
    strict: bool | None = None,
) -> RunResult:
    """Apply every step of *spec* to *table*, recording per-step timings."""
    if spec.strict or (strict is not None and strict):
        effective_strict = True
    else:
        effective_strict = False
    ctx = RunContext(load=load or _empty_loader, strict=effective_strict)

    current = table
    timings: list[StepTiming] = []
    warnings: list[str] = []
    started = time.perf_counter()

    for index, step in enumerate(spec.steps):
        op = step["op"]
        operator = OPERATORS.get(op)
        if operator is None:  # defensive: spec validation already rejects this
            raise SpecError(f"unknown op {op!r}", index)
        step_started = time.perf_counter()
        try:
            current = operator(current, step, ctx)
        except SpecError as exc:
            if exc.step is None:
                raise SpecError(str(exc), index) from exc
            raise
        except DataError as exc:
            raise DataError(f"step {index + 1}: {exc}") from exc
        elapsed = (time.perf_counter() - step_started) * 1000
        timings.append(StepTiming(index=index, op=op, rows_out=len(current), ms=elapsed))

    total_ms = (time.perf_counter() - started) * 1000
    if len(current) == 0:
        warnings.append("the pipeline returned no rows")
    if not current.columns:
        warnings.append("the pipeline returned no columns")

    return RunResult(
        table=current,
        spec=spec,
        timings=timings,
        warnings=warnings,
        input_rows=len(table),
        elapsed_ms=total_ms,
    )


def resolve_input(path: str | Path, base_dir: Path) -> Path:
    candidate = Path(path).expanduser()
    if candidate.is_absolute():
        return candidate
    resolved = (base_dir / candidate).resolve()
    if resolved.exists():
        return resolved
    if len(candidate.parts) == 1:
        try:
            return resolve_sample(candidate.name)
        except DataError:
            pass
    return resolved


def _guard(path: Path, roots: Iterable[Path] | None) -> Path:
    resolved = path.resolve()
    if roots:
        allowed = [root.resolve() for root in roots]
        if not any(resolved == root or root in resolved.parents for root in allowed):
            raise DataError(f"access to {resolved} is outside the configured data roots")
    return resolved


def make_loader(base_dir: Path, roots: Iterable[Path] | None = None) -> TableSource:
    def load(path: str) -> Table:
        target = _guard(resolve_input(path, base_dir), roots)
        return load_table(target)

    return load


def execute(
    raw_spec: Mapping[str, Any] | str | bytes | Iterable[dict[str, Any]],
    *,
    table: Table | None = None,
    input_path: str | Path | None = None,
    base_dir: Path | None = None,
    roots: Iterable[Path] | None = None,
    max_rows: int | None = None,
    strict: bool = False,
) -> RunResult:
    """Parse *raw_spec*, load its input if needed, and run it."""
    spec = parse_spec(raw_spec)
    base = Path(base_dir) if base_dir is not None else Path.cwd()

    if table is None:
        source = str(input_path) if input_path is not None else spec.source
        if not source:
            raise SpecError("no input dataset: pass --input or set 'source' in the spec")
        target = _guard(resolve_input(source, base), roots)
        table = load_table(target, max_rows=max_rows)

    # Joins resolve relative to the spec/input location, which is the base dir.
    return run_pipeline(table, spec, load=make_loader(base, roots), strict=strict)
