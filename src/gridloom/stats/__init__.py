"""Statistical profiler, hypothesis selection, forecasting and modeling."""

from __future__ import annotations

from .forecasting import conformal_interval, smape
from .hypothesis import TestResult, compare_two_samples
from .modeling import detect_target_kind, suspect_leakage
from .profiler import DatasetProfile, profile_table

__all__ = [
    "DatasetProfile",
    "TestResult",
    "compare_two_samples",
    "conformal_interval",
    "detect_target_kind",
    "profile_table",
    "smape",
    "suspect_leakage",
]
