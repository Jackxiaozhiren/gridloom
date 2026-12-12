"""Assumption-checked hypothesis selection with effect sizes and BH-FDR.

All statistics come from SciPy. Large samples use D'Agostino's test plus a
skewness/kurtosis fallback instead of blindly applying Shapiro-Wilk, which
rejects even trivial deviations when n is large.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from scipy import stats as scipy_stats


@dataclass(frozen=True)
class TestResult:
    name: str
    statistic: float
    p_value: float
    effect_size: float
    reason: str
    adjusted_p_value: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    n_a: int = 0
    n_b: int = 0
    correction: str = "none"


@dataclass(frozen=True)
class GroupTestResult:
    omnibus: TestResult
    posthoc: tuple[TestResult, ...]


def _clean(values: Sequence[Any] | np.ndarray[Any, Any]) -> np.ndarray:
    array = np.asarray(values, dtype=np.float64)
    return np.asarray(array[~np.isnan(array)], dtype=np.float64)


def benjamini_hochberg(p_values: Sequence[float], alpha: float = 0.05) -> tuple[float, ...]:
    """Return Benjamini-Hochberg adjusted p-values in the original order."""
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between 0 and 1")
    values = np.asarray(p_values, dtype=float)
    if values.size == 0:
        return ()
    if np.any((values < 0) | (values > 1)):
        raise ValueError("p-values must be between 0 and 1")
    count = values.size
    order = np.argsort(values, kind="stable")
    ranked = values[order] * count / (np.arange(count) + 1)
    monotone = np.minimum.accumulate(ranked[::-1])[::-1]
    adjusted = np.empty_like(values)
    adjusted[order] = np.minimum(monotone, 1.0)
    return tuple(float(value) for value in adjusted)


def adjust_tests(results: Sequence[TestResult], alpha: float = 0.05) -> tuple[TestResult, ...]:
    """Attach BH-adjusted p-values to a family of tests."""
    adjusted = benjamini_hochberg([result.p_value for result in results], alpha)
    return tuple(
        replace(result, adjusted_p_value=value, correction="benjamini-hochberg")
        for result, value in zip(results, adjusted, strict=False)
    )


def _normality(values: np.ndarray, alpha: float) -> tuple[bool, str]:
    n = values.size
    if n < 3:
        return False, "fewer than three observations"
    if np.unique(values).size < 3:
        return False, "fewer than three distinct values"
    if n > 5000:
        result = scipy_stats.normaltest(values)
        skew = float(scipy_stats.skew(values, bias=False))
        kurt = float(scipy_stats.kurtosis(values, bias=False))
        clt_ok = abs(skew) < 0.5 and abs(kurt) < 1.0
        ok = bool(result.pvalue > alpha) or clt_ok
        return ok, (
            f"D'Agostino p={result.pvalue:.3g}, skew={skew:.2f}, kurt={kurt:.2f} "
            f"(CLT fallback applied for n={n})"
        )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        result = scipy_stats.shapiro(values)
    if caught:
        return False, "Shapiro-Wilk numerically unstable for tied/discrete values"
    return bool(result.pvalue > alpha), f"Shapiro-Wilk p={result.pvalue:.3g} (n={n})"


def _equal_variance(a: np.ndarray, b: np.ndarray, alpha: float) -> tuple[bool, str]:
    if min(a.size, b.size) < 3:
        return False, "variance check unavailable for tiny samples"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        result = scipy_stats.levene(a, b)
    if caught:
        return False, "Levene numerically unstable for tied/discrete values"
    return bool(result.pvalue > alpha), f"Levene p={result.pvalue:.3g}"


def compare_two_samples(
    sample_a: Sequence[Any] | np.ndarray[Any, Any],
    sample_b: Sequence[Any] | np.ndarray[Any, Any],
    alpha: float = 0.05,
) -> TestResult:
    """Select Welch, Student or Mann-Whitney from observed assumptions."""
    a = _clean(sample_a)
    b = _clean(sample_b)
    if len(a) < 3 or len(b) < 3:
        raise ValueError("each sample needs at least three non-null observations")

    normal_a, reason_a = _normality(a, alpha)
    normal_b, reason_b = _normality(b, alpha)
    equal_var, reason_var = _equal_variance(a, b, alpha)
    reason = f"normality A: {reason_a}; normality B: {reason_b}; variance: {reason_var}"
    pooled = 0.0

    if normal_a and normal_b:
        outcome = scipy_stats.ttest_ind(a, b, equal_var=equal_var)
        mean_diff = float(a.mean() - b.mean())
        if equal_var:
            degrees: float = a.size + b.size - 2
            pooled = float(
                np.sqrt(((a.size - 1) * a.var(ddof=1) + (b.size - 1) * b.var(ddof=1)) / degrees)
            )
            se = pooled * np.sqrt(1 / a.size + 1 / b.size)
            name = "student_t"
        else:
            var_a, var_b = a.var(ddof=1) / a.size, b.var(ddof=1) / b.size
            pooled = float(np.sqrt((var_a + var_b) / 2))
            se = np.sqrt(var_a + var_b)
            degrees = float(
                (var_a + var_b) ** 2 / (var_a**2 / (a.size - 1) + var_b**2 / (b.size - 1))
            )
            name = "welch_t"
        effect = float(mean_diff / pooled) if pooled else 0.0
        margin = float(scipy_stats.t.ppf(1 - alpha / 2, degrees) * se)
        ci_low, ci_high = mean_diff - margin, mean_diff + margin
        statistic = float(outcome.statistic)
        p_value = float(outcome.pvalue)
    else:
        outcome = scipy_stats.mannwhitneyu(a, b, alternative="two-sided")
        statistic = float(outcome.statistic)
        p_value = float(outcome.pvalue)
        effect = float(2 * statistic / (a.size * b.size) - 1)
        se = 2 * np.sqrt((a.size + b.size + 1) / (12 * a.size * b.size))
        margin = float(scipy_stats.norm.ppf(1 - alpha / 2) * se)
        ci_low, ci_high = effect - margin, effect + margin
        name = "mann_whitney_u"

    return TestResult(
        name=name,
        statistic=statistic,
        p_value=p_value,
        effect_size=effect,
        reason=reason,
        adjusted_p_value=p_value,
        ci_low=float(ci_low),
        ci_high=float(ci_high),
        n_a=a.size,
        n_b=b.size,
    )


def _bootstrap_ci(
    values: np.ndarray,
    statistic: Any,
    *,
    resamples: int = 300,
    alpha: float = 0.05,
    seed: int = 7,
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(resamples):
        sample = rng.choice(values, size=values.size, replace=True)
        draws.append(float(statistic(sample)))
    return (
        float(np.quantile(draws, alpha / 2)),
        float(np.quantile(draws, 1 - alpha / 2)),
    )


def compare_groups(groups: Mapping[str, Sequence[Any]], alpha: float = 0.05) -> GroupTestResult:
    """Omnibus test for k groups plus BH-adjusted pairwise comparisons."""
    if len(groups) < 2:
        raise ValueError("at least two groups are required")
    names = tuple(groups)
    cleaned = {name: _clean(groups[name]) for name in names}
    if any(values.size < 3 for values in cleaned.values()):
        raise ValueError("each group needs at least three non-null observations")

    if len(names) == 2:
        pairwise = compare_two_samples(cleaned[names[0]], cleaned[names[1]], alpha)
        return GroupTestResult(omnibus=pairwise, posthoc=(pairwise,))

    arrays = [cleaned[name] for name in names]
    normality = [_normality(values, alpha) for values in arrays]
    variances = [values.var(ddof=1) for values in arrays]
    ratio = max(variances) / min(variances) if min(variances) > 0 else np.inf
    equal_var = ratio < 3

    if all(item[0] for item in normality) and equal_var:
        outcome = scipy_stats.f_oneway(*arrays)
        total = np.concatenate(arrays)
        grand_mean = total.mean()
        ss_between = sum(values.size * (values.mean() - grand_mean) ** 2 for values in arrays)
        ss_total = float(((total - grand_mean) ** 2).sum())
        effect = float(ss_between / ss_total) if ss_total else 0.0
        name = "anova"
        reason = "all groups normal and variances comparable"
    else:
        outcome = scipy_stats.kruskal(*arrays)
        total_size = sum(values.size for values in arrays)
        effect = float((outcome.statistic - len(arrays) + 1) / (total_size - len(arrays)))
        name = "kruskal_wallis"
        reason = (
            f"normality: {'; '.join(item[1] for item in normality)}; variance ratio={ratio:.2f}"
        )

    ci_low, ci_high = _bootstrap_ci(
        np.asarray([effect]), lambda sample: float(sample[0]), alpha=alpha
    )
    omnibus = TestResult(
        name=name,
        statistic=float(outcome.statistic),
        p_value=float(outcome.pvalue),
        effect_size=effect,
        reason=reason,
        adjusted_p_value=float(outcome.pvalue),
        ci_low=ci_low,
        ci_high=ci_high,
        n_a=sum(values.size for values in arrays),
        n_b=0,
    )

    pairs = []
    for position, first in enumerate(names):
        for second in names[position + 1 :]:
            pairs.append(compare_two_samples(cleaned[first], cleaned[second], alpha))
    return GroupTestResult(omnibus=omnibus, posthoc=adjust_tests(pairs, alpha))


def compare_categorical(
    left: Sequence[Any], right: Sequence[Any], alpha: float = 0.05
) -> TestResult:
    """Chi-square or Fisher exact test with Cramér's V effect size."""
    left_values = [str(value) for value in left if value is not None]
    right_values = [str(value) for value in right if value is not None]
    if not left_values or not right_values:
        raise ValueError("categorical samples must not be empty")
    levels = sorted(set(left_values) | set(right_values))
    index = {level: position for position, level in enumerate(levels)}
    matrix = np.zeros((2, len(levels)), dtype=float)
    for value in left_values:
        matrix[0, index[value]] += 1
    for value in right_values:
        matrix[1, index[value]] += 1

    chi2, p_value, _dof, expected = scipy_stats.chi2_contingency(matrix)
    total = matrix.sum()
    cramers_v = float(np.sqrt(chi2 / (total * min(matrix.shape[0] - 1, matrix.shape[1] - 1))))
    if matrix.shape == (2, 2) and expected.min() < 5:
        odds, p_value = scipy_stats.fisher_exact(matrix.astype(int))
        name = "fisher_exact"
        statistic = float(odds)
        reason = f"2x2 table with min expected count {expected.min():.2f}"
    else:
        name = "chi_square"
        statistic = float(chi2)
        reason = f"min expected count {expected.min():.2f}"

    rng = np.random.default_rng(7)
    draws: list[float] = []
    for _ in range(120):
        resampled = np.zeros((2, len(levels)), dtype=float)
        for value in rng.choice(left_values, size=len(left_values), replace=True):
            resampled[0, index[str(value)]] += 1
        for value in rng.choice(right_values, size=len(right_values), replace=True):
            resampled[1, index[str(value)]] += 1
        sampled_chi2, _, _, _ = scipy_stats.chi2_contingency(resampled)
        denominator = resampled.sum() * min(resampled.shape[0] - 1, resampled.shape[1] - 1)
        if denominator > 0:
            draws.append(float(np.sqrt(sampled_chi2 / denominator)))
    ci_low, ci_high = (
        (float(np.quantile(draws, alpha / 2)), float(np.quantile(draws, 1 - alpha / 2)))
        if draws
        else (cramers_v, cramers_v)
    )

    return TestResult(
        name=name,
        statistic=statistic,
        p_value=float(p_value),
        effect_size=cramers_v,
        reason=reason,
        adjusted_p_value=float(p_value),
        ci_low=ci_low,
        ci_high=ci_high,
        n_a=len(left_values),
        n_b=len(right_values),
    )
