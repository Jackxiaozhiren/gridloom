"""Assumption-checked two-sample hypothesis selection.

Phase 0 implements the core selector with real SciPy computations. Phase 2 adds
multi-group tests, BH-FDR correction, confidence intervals and Cramér's V.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy import stats as scipy_stats


@dataclass(frozen=True)
class TestResult:
    name: str
    statistic: float
    p_value: float
    effect_size: float
    reason: str


def _clean(values: Sequence[float]) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    return array[~np.isnan(array)]


def compare_two_samples(
    sample_a: Sequence[float], sample_b: Sequence[float], alpha: float = 0.05
) -> TestResult:
    """Choose Welch/Student t-test or Mann-Whitney U from observed assumptions."""
    a = _clean(sample_a)
    b = _clean(sample_b)
    if len(a) < 3 or len(b) < 3:
        raise ValueError("each sample needs at least three non-null observations")

    def normal_enough(values: np.ndarray) -> bool:
        if len(values) < 3 or len(values) > 5000:
            return False
        return bool(scipy_stats.shapiro(values).pvalue > alpha)

    normal = normal_enough(a) and normal_enough(b)
    equal_variance = bool(scipy_stats.levene(a, b).pvalue > alpha)
    if normal:
        outcome = scipy_stats.ttest_ind(a, b, equal_var=equal_variance)
        pooled = np.sqrt(
            ((len(a) - 1) * a.var(ddof=1) + (len(b) - 1) * b.var(ddof=1)) / (len(a) + len(b) - 2)
        )
        effect = float((a.mean() - b.mean()) / pooled) if pooled else 0.0
        name = "student_t" if equal_variance else "welch_t"
        reason = (
            "Shapiro-Wilk and Levene assumptions satisfied"
            if equal_variance
            else "unequal variances"
        )
    else:
        outcome = scipy_stats.mannwhitneyu(a, b, alternative="two-sided")
        effect = float(2 * outcome.statistic / (len(a) * len(b)) - 1)
        name = "mann_whitney_u"
        reason = "normality or variance assumption violated"
    return TestResult(
        name=name,
        statistic=float(outcome.statistic),
        p_value=float(outcome.pvalue),
        effect_size=effect,
        reason=reason,
    )
