"""LightGBM tabular modelling with deterministic TreeSHAP explanations.

Raw model outputs (log-odds / margins) and probabilities are kept separate:
``raw_predictions`` are what SHAP values add up to, while ``probabilities`` are
the calibrated-looking class probabilities for reporting only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
import shap
from lightgbm import LGBMClassifier, LGBMRegressor
from scipy import stats as scipy_stats
from sklearn.metrics import accuracy_score, f1_score, r2_score
from sklearn.model_selection import KFold, StratifiedKFold


@dataclass(frozen=True)
class GlobalFeature:
    feature: str
    importance: float


@dataclass(frozen=True)
class WaterfallPart:
    feature: str
    value: str
    contribution: float


@dataclass(frozen=True)
class ModelResult:
    task: str
    feature_names: tuple[str, ...]
    cv_summary: Mapping[str, float]
    global_importance: tuple[GlobalFeature, ...]
    shap_values: tuple[tuple[float, ...], ...]
    base_value: float
    raw_predictions: tuple[float, ...]
    probabilities: tuple[tuple[float, ...], ...]
    waterfall: tuple[WaterfallPart, ...]
    leakage_warnings: tuple[str, ...]
    class_index: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "feature_names": list(self.feature_names),
            "cv_summary": dict(self.cv_summary),
            "global_importance": [
                {"feature": item.feature, "importance": item.importance}
                for item in self.global_importance
            ],
            "shap_values": [list(row) for row in self.shap_values],
            "base_value": self.base_value,
            "raw_predictions": list(self.raw_predictions),
            "probabilities": [list(row) for row in self.probabilities],
            "waterfall": [
                {"feature": part.feature, "value": part.value, "contribution": part.contribution}
                for part in self.waterfall
            ],
            "leakage_warnings": list(self.leakage_warnings),
            "class_index": self.class_index,
        }


def detect_target_kind(values: Sequence[Any]) -> str:
    """Classify a target as binary, multiclass or regression from its values."""
    present = [value for value in values if value is not None]
    if not present:
        raise ValueError("target column has no values")
    numeric = all(
        isinstance(value, (int, float, np.integer, np.floating)) and not isinstance(value, bool)
        for value in present
    )
    unique = len({str(value) for value in present})
    if not numeric:
        return "binary" if unique == 2 else "multiclass"
    if unique <= 2:
        return "binary"
    if unique <= 10:
        return "multiclass"
    return "regression"


def suspect_leakage(frame: Mapping[str, Sequence[Any]], target: str) -> tuple[str, ...]:
    """Flag identifier-like columns and near-perfect target correlations."""
    if target not in frame:
        raise ValueError(f"unknown target column: {target}")
    names = [name for name in frame if name != target]
    target_raw = [frame[target][index] for index in range(min(len(frame[target]), _rows(frame)))]
    warnings: list[str] = []
    for name in names:
        lowered = name.lower()
        if any(token in lowered for token in ("id", "uuid", "secret", "hash")):
            warnings.append(f"{name}: identifier-like column name")
            continue
        values = [frame[name][index] for index in range(len(target_raw))]
        left = _numeric(values)
        right = _numeric(target_raw)
        if left.size >= 3 and right.size == left.size and np.std(right) > 0:
            correlation = float(np.corrcoef(left, right)[0, 1])
            if np.isfinite(correlation) and abs(correlation) > 0.999:
                warnings.append(f"{name}: |correlation|={correlation:.4f} with target")
            continue
        pairs = [
            (value, target)
            for value, target in zip(values, target_raw, strict=False)
            if value is not None and target is not None
        ]
        if pairs:
            left_text = [str(value).strip().lower() for value, _ in pairs]
            right_text = [str(target).strip().lower() for _, target in pairs]
            if len(set(left_text)) >= 2 and len(set(right_text)) >= 2:
                matrix = np.zeros((len(set(left_text)), len(set(right_text))), dtype=float)
                rows = {value: index for index, value in enumerate(sorted(set(left_text)))}
                cols = {value: index for index, value in enumerate(sorted(set(right_text)))}
                for left_value, right_value in zip(left_text, right_text, strict=False):
                    matrix[rows[left_value], cols[right_value]] += 1
                chi2 = float(scipy_stats.chi2_contingency(matrix)[0])
                denominator = matrix.sum() * min(matrix.shape[0] - 1, matrix.shape[1] - 1)
                v = float(np.sqrt(chi2 / denominator)) if denominator else 0.0
                if v > 0.99:
                    warnings.append(f"{name}: Cramer's V={v:.4f} with target (leakage risk)")
    return tuple(warnings)


def _rows(frame: Mapping[str, Sequence[Any]]) -> int:
    return max((len(values) for values in frame.values()), default=0)


def _numeric(values: Sequence[Any]) -> np.ndarray:
    numbers: list[float] = []
    for value in values:
        if value is None or isinstance(value, bool):
            continue
        if isinstance(value, (int, float, np.integer, np.floating)):
            numbers.append(float(value))
    return np.asarray(numbers, dtype=float)


def prepare_features(
    rows: Mapping[str, Sequence[Any]],
    target: str,
    *,
    drop_leakage: bool = True,
) -> tuple[pd.DataFrame, pd.Series, tuple[str, ...]]:
    """Build a numeric feature frame, dropping confirmed leakage columns."""
    if target not in rows:
        raise ValueError(f"unknown target column: {target}")
    warnings = suspect_leakage(rows, target)
    frame = pd.DataFrame({name: list(values) for name, values in rows.items()})
    y = pd.Series(frame[target])
    features = frame.drop(columns=[target])
    if drop_leakage:
        leaked = [warning.split(":", 1)[0] for warning in warnings]
        retained = [name for name in features.columns if name not in leaked]
        if retained:
            features = features[retained]
    encoded = pd.get_dummies(features, dummy_na=False)
    if encoded.shape[1] == 0:
        raise ValueError("no usable feature columns remain after leakage screening")
    return encoded, y, tuple(warnings)


def _raw_predictions(model: Any, features: pd.DataFrame, task: str) -> np.ndarray:
    try:
        raw = model.predict(features, raw_score=True)
    except TypeError:
        raw = model.predict(features)
    array = np.asarray(raw, dtype=float)
    if task != "regression" and array.ndim == 1:
        array = array.reshape(-1, 1)
    return array


def _expected_value(explainer: Any, task: str) -> tuple[float, int]:
    value = explainer.expected_value
    if isinstance(value, (list, tuple, np.ndarray)):
        array = np.asarray(value, dtype=float).ravel()
        if task == "binary" and array.size > 1:
            return float(array[1]), 1
        return float(array[0]), 0
    return float(value), 0


def _shap_matrix(
    values: Any,
    n_samples: int,
    n_features: int,
    task: str,
    class_index: int,
) -> np.ndarray:
    if isinstance(values, list):
        if task == "binary" and len(values) >= 2:
            array = np.asarray(values[class_index], dtype=float)
        else:
            array = np.asarray(values[0], dtype=float)
    else:
        array = np.asarray(values, dtype=float)
    if array.ndim == 3:
        array = array[:, :, class_index]
    if array.ndim != 2:
        raise ValueError(f"unexpected SHAP array shape: {array.shape}")
    if array.shape[0] != n_samples or array.shape[1] != n_features:
        # Some SHAP versions transpose binary outputs.
        if array.shape == (n_features, n_samples):
            array = array.T
        else:
            raise ValueError(f"unexpected SHAP matrix shape: {array.shape}")
    return array


def fit_model(
    rows: Mapping[str, Sequence[Any]],
    target: str,
    *,
    folds: int = 5,
    random_state: int = 7,
    max_shap_rows: int = 300,
) -> ModelResult:
    """Cross-validate LightGBM and compute TreeSHAP explanations on the full fit."""
    features, y_series, warnings = prepare_features(rows, target)
    y = y_series.to_numpy()
    task = detect_target_kind(y.tolist())
    n = len(features)
    if n < folds:
        folds = max(2, n // 2)

    if task == "regression":
        splitter: Any = KFold(n_splits=folds, shuffle=True, random_state=random_state)
        metrics: dict[str, list[float]] = {"rmse": [], "r2": []}
    else:
        codes = pd.factorize(y)[0]
        minimum_class = int(np.min(np.bincount(codes)))
        splitter = (
            StratifiedKFold(n_splits=folds, shuffle=True, random_state=random_state)
            if minimum_class >= folds
            else KFold(n_splits=folds, shuffle=True, random_state=random_state)
        )
        metrics = {"accuracy": [], "f1": []}

    for train_index, test_index in splitter.split(features, y):
        model: Any = (
            LGBMRegressor(
                n_estimators=80,
                learning_rate=0.1,
                num_leaves=15,
                verbosity=-1,
                random_state=random_state,
                n_jobs=1,
            )
            if task == "regression"
            else LGBMClassifier(
                n_estimators=80,
                learning_rate=0.1,
                num_leaves=15,
                verbosity=-1,
                random_state=random_state,
                n_jobs=1,
            )
        )
        model.fit(features.iloc[train_index], y[train_index])
        prediction = model.predict(features.iloc[test_index])
        if task == "regression":
            metrics["rmse"].append(float(np.sqrt(np.mean((prediction - y[test_index]) ** 2))))
            metrics["r2"].append(float(r2_score(y[test_index], prediction)))
        else:
            metrics["accuracy"].append(float(accuracy_score(y[test_index], prediction)))
            metrics["f1"].append(
                float(f1_score(y[test_index], prediction, average="weighted", zero_division=0))
            )

    final: Any = (
        LGBMRegressor(
            n_estimators=120,
            learning_rate=0.08,
            num_leaves=15,
            verbosity=-1,
            random_state=random_state,
            n_jobs=1,
        )
        if task == "regression"
        else LGBMClassifier(
            n_estimators=120,
            learning_rate=0.08,
            num_leaves=15,
            verbosity=-1,
            random_state=random_state,
            n_jobs=1,
        )
    )
    final.fit(features, y)

    explainer = shap.TreeExplainer(final)
    base_value, class_index = _expected_value(explainer, task)
    shap_matrix = _shap_matrix(
        explainer.shap_values(features), n, features.shape[1], task, class_index
    )
    raw_matrix = _raw_predictions(final, features, task)
    raw = raw_matrix if task == "regression" else raw_matrix[:, class_index]
    probabilities_array: np.ndarray = (
        np.asarray(final.predict_proba(features), dtype=float)
        if task != "regression"
        else np.zeros((n, 0), dtype=float)
    )

    importance = np.mean(np.abs(shap_matrix), axis=0)
    order = np.argsort(importance)[::-1]
    global_importance = tuple(
        GlobalFeature(feature=str(features.columns[index]), importance=float(importance[index]))
        for index in order
    )
    display_rows = min(max_shap_rows, n)
    waterfall = tuple(
        WaterfallPart(
            feature=str(features.columns[index]),
            value=str(features.iloc[0, index]),
            contribution=float(shap_matrix[0, index]),
        )
        for index in range(features.shape[1])
    )

    return ModelResult(
        task=task,
        feature_names=tuple(str(name) for name in features.columns),
        cv_summary={name: float(np.mean(values)) for name, values in metrics.items()},
        global_importance=global_importance,
        shap_values=tuple(
            tuple(float(value) for value in row) for row in shap_matrix[:display_rows]
        ),
        base_value=base_value,
        raw_predictions=tuple(float(value) for value in raw[:display_rows]),
        probabilities=(
            ()
            if task == "regression"
            else tuple(
                tuple(float(value) for value in row) for row in probabilities_array[:display_rows]
            )
        ),
        waterfall=waterfall,
        leakage_warnings=warnings,
        class_index=class_index,
    )
