"""Tabular engine: table model, safe expressions, operators, pipeline."""

from __future__ import annotations

from .pipeline import RunResult, StepTiming, execute, run_pipeline
from .spec import PipelineSpec, parse_spec
from .table import Table, from_records, infer_dtype

__all__ = [
    "PipelineSpec",
    "RunResult",
    "StepTiming",
    "Table",
    "execute",
    "from_records",
    "infer_dtype",
    "parse_spec",
    "run_pipeline",
]
