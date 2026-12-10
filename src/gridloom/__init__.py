"""Gridloom - a local-first workbench for tabular data.

Public surface:

    from gridloom import run_pipeline, load_table, parse_spec

The heavy lifting lives in :mod:`gridloom.engine`; server and CLI layers are
thin adapters around it.
"""

from __future__ import annotations

from .engine.pipeline import RunResult, execute, run_pipeline
from .engine.spec import PipelineSpec, parse_spec
from .engine.table import Table
from .io import load_table, write_table

__all__ = [
    "PipelineSpec",
    "RunResult",
    "Table",
    "load_table",
    "execute",
    "parse_spec",
    "run_pipeline",
    "write_table",
]

__version__ = "0.2.0.dev0"
