"""Statistical profiler, hypothesis selection, forecasting and modeling."""

from __future__ import annotations

from .forecasting import (
    ForecastPoint,
    ForecastResult,
    conformal_interval,
    empirical_coverage,
    forecast,
    rmse,
    smape,
)
from .hypothesis import (
    GroupTestResult,
    TestResult,
    adjust_tests,
    benjamini_hochberg,
    compare_categorical,
    compare_groups,
    compare_two_samples,
)
from .modeling import (
    GlobalFeature,
    ModelResult,
    WaterfallPart,
    detect_target_kind,
    fit_model,
    prepare_features,
    suspect_leakage,
)
from .profiler import ColumnProfile, DatasetProfile, profile_records, profile_table

__all__ = [
    "ColumnProfile",
    "DatasetProfile",
    "ForecastPoint",
    "ForecastResult",
    "GlobalFeature",
    "GroupTestResult",
    "ModelResult",
    "TestResult",
    "WaterfallPart",
    "adjust_tests",
    "benjamini_hochberg",
    "compare_categorical",
    "compare_groups",
    "compare_two_samples",
    "conformal_interval",
    "detect_target_kind",
    "empirical_coverage",
    "fit_model",
    "forecast",
    "prepare_features",
    "profile_records",
    "profile_table",
    "rmse",
    "smape",
    "suspect_leakage",
]
