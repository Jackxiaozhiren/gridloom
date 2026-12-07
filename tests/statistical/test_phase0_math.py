"""Phase 0 mathematical primitives with deterministic ground truth."""

from __future__ import annotations

import numpy as np

from gridloom.stats import (
    conformal_interval,
    detect_target_kind,
    smape,
    suspect_leakage,
)
from gridloom.stats.forecasting import empirical_coverage
from gridloom.stats.hypothesis import compare_two_samples


def test_two_sample_test_detects_a_real_shift() -> None:
    rng = np.random.default_rng(7)
    left = rng.normal(0.0, 1.0, 120)
    right = rng.normal(1.5, 1.0, 120)
    result = compare_two_samples(left, right)
    assert result.name in {"student_t", "welch_t", "mann_whitney_u"}
    assert result.p_value < 0.01
    assert abs(result.effect_size) > 0.5


def test_null_shift_is_not_declared_significant() -> None:
    rng = np.random.default_rng(11)
    left = rng.normal(0.0, 1.0, 80)
    right = rng.normal(0.0, 1.0, 80)
    result = compare_two_samples(left, right)
    assert result.p_value > 0.01


def test_smape_and_conformal_interval_are_mathematically_consistent() -> None:
    assert smape([100, 200], [110, 180]) > 0
    assert smape([100, 200], [100, 200]) == 0
    rng = np.random.default_rng(3)
    residuals = np.abs(rng.normal(0, 1, 500))
    interval = conformal_interval(residuals, 0.90)
    assert interval[0] == -interval[1]
    holdout = np.abs(rng.normal(0, 1, 500))
    assert empirical_coverage(holdout, interval) >= 0.85


def test_target_detection_and_leakage_screening() -> None:
    assert detect_target_kind([0, 1, 0, 1]) == "binary"
    assert detect_target_kind(list(range(20))) == "regression"
    frame = {
        "customer_id": ["A", "B", "C", "D"],
        "signal": [1.0, 2.0, 3.0, 4.0],
        "target": [2.0, 4.0, 6.0, 8.0],
    }
    warnings = suspect_leakage(frame, "target")
    assert any("customer_id" in warning for warning in warnings)
    assert any("signal" in warning for warning in warnings)
