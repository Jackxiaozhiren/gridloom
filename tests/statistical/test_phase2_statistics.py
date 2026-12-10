"""Phase 2 mathematical acceptance tests with synthetic ground truth.

Every number asserted here is produced by a real algorithm. The tests print
their measured metrics so the Phase 2 report can quote actual terminal output.
"""

from __future__ import annotations

import numpy as np
import pytest

from gridloom.stats import (
    benjamini_hochberg,
    compare_categorical,
    compare_groups,
    compare_two_samples,
    fit_model,
    forecast,
    profile_records,
)


def test_profile_detects_missing_outliers_and_leakage() -> None:
    rng = np.random.default_rng(11)
    n = 300
    signal = rng.normal(size=n)
    target = 3 * signal + rng.normal(0, 0.1, n)
    values = {
        "customer_id": [f"C{index}" for index in range(n)],
        "constant": np.ones(n),
        "signal": signal,
        "missing": np.where(rng.random(n) < 0.25, np.nan, rng.normal(size=n)),
        "outliers": np.concatenate([rng.normal(size=n - 5), np.full(5, 50.0)]),
        "target": target,
    }
    profile = profile_records(values, target="target")
    by_name = {column.name: column for column in profile.columns}

    assert by_name["missing"].missing_ratio > 0.15
    assert by_name["customer_id"].unique_ratio > 0.95
    assert by_name["constant"].distinct_count == 1
    assert by_name["outliers"].iqr_outlier_ratio is not None
    assert by_name["outliers"].iqr_outlier_ratio > 0
    assert by_name["outliers"].mad_outlier_ratio is not None
    assert by_name["signal"].skewness is not None
    assert any("correlation" in warning for warning in by_name["signal"].warnings)
    assert any("identifier" in warning for warning in by_name["customer_id"].warnings)
    assert any("constant" in warning for warning in by_name["constant"].warnings)
    print("\nPROFILE warnings:", profile.warnings[:5])


def test_monte_carlo_type_i_error_and_bh_fdr() -> None:
    rng = np.random.default_rng(42)
    p_values: list[float] = []
    for _ in range(1000):
        left = rng.normal(size=40)
        right = rng.normal(size=40)
        p_values.append(compare_two_samples(left, right).p_value)
    observed = float(np.mean(np.asarray(p_values) < 0.05))
    assert 0.035 <= observed <= 0.065
    print(f"\nTYPE_I_ERROR alpha=0.05 observed={observed:.3f} n=1000")

    mixed_p: list[float] = []
    is_alternative: list[bool] = []
    for index in range(200):
        left = rng.normal(size=60)
        right = rng.normal(size=60) + (0.9 if index % 2 else 0.0)
        mixed_p.append(compare_two_samples(left, right).p_value)
        is_alternative.append(index % 2 == 1)
    adjusted = benjamini_hochberg(mixed_p, alpha=0.05)
    rejected = [index for index, value in enumerate(adjusted) if value < 0.05]
    false_discoveries = sum(1 for index in rejected if not is_alternative[index])
    true_discoveries = sum(1 for index in rejected if is_alternative[index])
    fdr = false_discoveries / max(len(rejected), 1)
    power = true_discoveries / sum(is_alternative)
    assert fdr <= 0.10
    assert power >= 0.80
    print(
        f"BH_FDR rejected={len(rejected)} false={false_discoveries} fdr={fdr:.3f} power={power:.3f}"
    )


def test_large_sample_normality_does_not_force_nonparametric() -> None:
    rng = np.random.default_rng(5)
    left = rng.normal(size=6000)
    right = rng.normal(0.02, 1, 6000)
    result = compare_two_samples(left, right)
    assert result.name in {"student_t", "welch_t"}
    assert "D'Agostino" in result.reason
    assert result.ci_low is not None and result.ci_high is not None
    print(f"\nLARGE_N test={result.name} p={result.p_value:.3f}")


def test_group_and_categorical_tests_return_full_contract() -> None:
    rng = np.random.default_rng(13)
    groups = {
        "A": rng.normal(0, 1, 50),
        "B": rng.normal(0.4, 1, 50),
        "C": rng.normal(0.8, 1, 50),
    }
    suite = compare_groups(groups)
    assert suite.posthoc
    for result in (suite.omnibus, *suite.posthoc):
        assert 0 <= result.p_value <= 1
        assert result.adjusted_p_value is not None
        assert result.ci_low is not None and result.ci_high is not None
        assert np.isfinite(result.effect_size)

    categorical = compare_categorical(
        ["yes"] * 40 + ["no"] * 10,
        ["yes"] * 10 + ["no"] * 40,
    )
    assert categorical.name in {"chi_square", "fisher_exact"}
    assert categorical.effect_size > 0
    assert categorical.p_value < 0.001


def test_conformal_coverage_and_model_selection_table() -> None:
    rng = np.random.default_rng(3)
    length = 240
    timeline = np.arange(length)
    series = (
        10 + 0.05 * timeline + 5 * np.sin(2 * np.pi * timeline / 12) + rng.normal(0, 0.7, length)
    )
    result = forecast(series, season_length=12, coverage=0.90)
    names = {score.name for score in result.scores}
    assert {"SeasonalNaive", "AutoETS", "LightGBM"} <= names
    assert result.selected_model in names
    assert 0.85 <= result.empirical_coverage <= 1.0
    assert result.mean_interval_width > 0
    assert len(result.points) == result.split_sizes[2]
    print("\nFORECAST scores:", result.score_table())
    print(
        f"FORECAST selected={result.selected_model} coverage={result.empirical_coverage:.3f} "
        f"target={result.target_coverage:.2f} width={result.mean_interval_width:.3f}"
    )


def test_treeshap_conservation_and_signal_ranking() -> None:
    rng = np.random.default_rng(0)
    n = 240
    signal = rng.normal(size=n)
    noise_a = rng.normal(size=n)
    noise_b = rng.normal(size=n)
    target = (signal * 2 + noise_a * 0.1 > 0).astype(int)
    result = fit_model(
        {
            "signal": signal,
            "noise_a": noise_a,
            "noise_b": noise_b,
            "target": target,
        },
        "target",
        folds=5,
    )
    errors = [
        abs(result.base_value + sum(row) - raw)
        for row, raw in zip(result.shap_values, result.raw_predictions, strict=False)
    ]
    assert max(errors) < 1e-4
    assert result.global_importance[0].feature == "signal"
    assert result.task == "binary"
    assert result.probabilities and all(len(row) == 2 for row in result.probabilities)
    assert result.waterfall
    print(
        f"\nSHAP max_conservation_error={max(errors):.2e} "
        f"top={result.global_importance[0].feature} cv={result.cv_summary}"
    )


@pytest.mark.parametrize("coverage", [0.90, 0.95])
def test_conformal_interval_supports_both_targets(coverage: float) -> None:
    rng = np.random.default_rng(21)
    length = 240
    timeline = np.arange(length)
    series = (
        10 + 0.03 * timeline + 4 * np.sin(2 * np.pi * timeline / 12) + rng.normal(0, 0.6, length)
    )
    result = forecast(series, season_length=12, coverage=coverage)
    assert result.empirical_coverage >= coverage - 0.10
    print(f"COVERAGE target={coverage:.2f} observed={result.empirical_coverage:.3f}")


def test_treeshap_regression_conservation_and_signal() -> None:
    rng = np.random.default_rng(31)
    n = 180
    strong = rng.normal(size=n)
    weak = rng.normal(size=n)
    target = 2.5 * strong - 1.2 * weak + rng.normal(0, 0.2, n)
    result = fit_model({"strong": strong, "weak": weak, "target": target}, "target", folds=5)
    errors = [
        abs(result.base_value + sum(row) - raw)
        for row, raw in zip(result.shap_values, result.raw_predictions, strict=False)
    ]
    assert result.task == "regression"
    assert max(errors) < 1e-4
    assert result.global_importance[0].feature == "strong"
    assert result.probabilities == ()
    print(f"\nREGRESSION_SHAP max_err={max(errors):.2e} top={result.global_importance[0].feature}")


def test_treeshap_multiclass_dimensions_and_conservation() -> None:
    rng = np.random.default_rng(37)
    n = 180
    first = rng.normal(size=n)
    second = rng.normal(size=n)
    target = (first + second > 0).astype(int) + (first * second > 1).astype(int)
    result = fit_model({"first": first, "second": second, "target": target}, "target", folds=5)
    errors = [
        abs(result.base_value + sum(row) - raw)
        for row, raw in zip(result.shap_values, result.raw_predictions, strict=False)
    ]
    assert result.task == "multiclass"
    assert len(set(target.tolist())) == 3
    assert len(result.probabilities[0]) == 3
    assert max(errors) < 1e-4
    assert len(result.feature_names) == 2
    print(
        f"MULTICLASS_SHAP max_err={max(errors):.2e} classes={len(result.probabilities[0])} "
        f"class_index={result.class_index}"
    )


def test_conformal_interval_width_is_monotonic() -> None:
    rng = np.random.default_rng(3)
    timeline = np.arange(240)
    series = 10 + 0.05 * timeline + 5 * np.sin(2 * np.pi * timeline / 12) + rng.normal(0, 0.7, 240)
    narrow = forecast(series, season_length=12, coverage=0.90)
    wide = forecast(series, season_length=12, coverage=0.95)
    assert wide.mean_interval_width >= narrow.mean_interval_width
    assert wide.selected_model == narrow.selected_model
    print(
        f"CONFORMAL_MONOTONIC width90={narrow.mean_interval_width:.4f} "
        f"width95={wide.mean_interval_width:.4f}"
    )


def test_large_sample_heteroscedasticity_falls_back_to_welch() -> None:
    rng = np.random.default_rng(19)
    left = rng.normal(0, 1, 6000)
    right = rng.normal(0, 3, 6000)
    result = compare_two_samples(left, right)
    assert result.name == "welch_t"
    assert "Levene p=0" in result.reason
    assert result.n_a == 6000 and result.n_b == 6000
    print(f"HETEROSCEDASTIC fallback={result.name} Levene rejected")
