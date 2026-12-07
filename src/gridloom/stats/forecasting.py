"""Forecasting metrics and non-parametric conformal interval primitives.

Phase 0 provides the deterministic scoring and calibration primitives used by
the forward-chaining model comparison implemented in Phase 2.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def smape(actual: Sequence[float], predicted: Sequence[float]) -> float:
    """Symmetric mean absolute percentage error, in percent."""
    truth = np.asarray(actual, dtype=float)
    estimate = np.asarray(predicted, dtype=float)
    if truth.shape != estimate.shape or truth.size == 0:
        raise ValueError("actual and predicted must be equal non-empty sequences")
    denominator = np.abs(truth) + np.abs(estimate)
    safe = np.where(denominator == 0, 1.0, denominator)
    return float(200.0 * np.mean(np.abs(estimate - truth) / safe))


def conformal_interval(residuals: Sequence[float], coverage: float = 0.90) -> tuple[float, float]:
    """Split-conformal two-sided interval from held-out absolute residuals."""
    if not 0 < coverage < 1:
        raise ValueError("coverage must be between 0 and 1")
    values = np.asarray(residuals, dtype=float)
    if values.size == 0:
        raise ValueError("calibration residuals must not be empty")
    quantile = min(1.0, np.ceil((values.size + 1) * coverage) / values.size)
    half_width = float(np.quantile(values, quantile, method="lower"))
    return (-half_width, half_width)


def empirical_coverage(residuals: Sequence[float], interval: tuple[float, float]) -> float:
    """Fraction of residuals covered by a symmetric interval."""
    values = np.asarray(residuals, dtype=float)
    if values.size == 0:
        raise ValueError("residuals must not be empty")
    low, high = interval
    return float(np.mean((values >= low) & (values <= high)))
