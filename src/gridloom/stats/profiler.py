"""Automatic data health checks and modelling-leakage screening.

Every metric is computed from the supplied values with NumPy/SciPy; no result is
hardcoded. The profiler also works directly over a :class:`DuckLake` table so
the API layer can reuse it without copying data into another dataframe.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import stats as scipy_stats

from ..core.data_engine import DuckLake, quote_identifier


@dataclass(frozen=True)
class ColumnProfile:
    name: str
    dtype: str
    null_count: int
    distinct_count: int
    missing_ratio: float = 0.0
    unique_ratio: float = 0.0
    skewness: float | None = None
    kurtosis: float | None = None
    iqr_outlier_ratio: float | None = None
    mad_outlier_ratio: float | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class DatasetProfile:
    rows: int
    columns: tuple[ColumnProfile, ...]
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "rows": self.rows,
            "columns": [
                {
                    "name": column.name,
                    "dtype": column.dtype,
                    "null_count": column.null_count,
                    "distinct_count": column.distinct_count,
                    "missing_ratio": column.missing_ratio,
                    "unique_ratio": column.unique_ratio,
                    "skewness": column.skewness,
                    "kurtosis": column.kurtosis,
                    "iqr_outlier_ratio": column.iqr_outlier_ratio,
                    "mad_outlier_ratio": column.mad_outlier_ratio,
                    "warnings": list(column.warnings),
                }
                for column in self.columns
            ],
            "warnings": list(self.warnings),
        }


def _present(values: Sequence[Any]) -> list[Any]:
    out: list[Any] = []
    for value in values:
        if value is None or value == "":
            continue
        if isinstance(value, float) and np.isnan(value):
            continue
        out.append(value)
    return out


def _numeric(values: Sequence[Any]) -> np.ndarray:
    numbers: list[float] = []
    for value in _present(values):
        if isinstance(value, (bool, str)):
            continue
        if isinstance(value, (int, float, np.integer, np.floating)):
            numbers.append(float(value))
    return np.asarray(numbers, dtype=float)


def _dtype(values: Sequence[Any]) -> str:
    present = _present(values)
    if not present:
        return "empty"
    if all(isinstance(value, bool) for value in present):
        return "bool"
    if all(isinstance(value, (int, np.integer)) for value in present):
        return "int"
    if all(isinstance(value, (int, float, np.integer, np.floating)) for value in present):
        return "float"
    return "text"


def _finite(value: float) -> float | None:
    return float(value) if np.isfinite(value) else None


def _base_metrics(name: str, values: Sequence[Any]) -> dict[str, Any]:
    total = len(values)
    present = _present(values)
    numbers = _numeric(values)
    missing = total - len(present)
    distinct = len({str(value) for value in present})
    skewness = kurtosis = iqr_ratio = mad_ratio = None

    if numbers.size >= 3 and np.std(numbers) > 0:
        skewness = _finite(float(scipy_stats.skew(numbers, bias=False)))
        kurtosis = _finite(float(scipy_stats.kurtosis(numbers, bias=False)))
        q1, q3 = np.percentile(numbers, [25, 75])
        iqr = float(q3 - q1)
        if iqr > 0:
            iqr_ratio = float(np.mean((numbers < q1 - 1.5 * iqr) | (numbers > q3 + 1.5 * iqr)))
        median = float(np.median(numbers))
        mad = float(np.median(np.abs(numbers - median)))
        if mad > 0:
            robust_z = 0.6745 * (numbers - median) / mad
            mad_ratio = float(np.mean(np.abs(robust_z) > 3.5))

    return {
        "name": name,
        "dtype": _dtype(values),
        "null_count": missing,
        "distinct_count": distinct,
        "missing_ratio": missing / total if total else 0.0,
        "unique_ratio": distinct / total if total else 0.0,
        "skewness": skewness,
        "kurtosis": kurtosis,
        "iqr_outlier_ratio": iqr_ratio,
        "mad_outlier_ratio": mad_ratio,
    }


def _structural_warning(name: str, metrics: dict[str, Any], rows: int) -> str | None:
    if metrics["distinct_count"] <= 1 and rows > 1:
        return f"{name}: constant column, no modelling information"
    if rows > 20 and metrics["unique_ratio"] > 0.95:
        looks_like_key = metrics["dtype"] in {"text", "bool"} or any(
            token in name.lower() for token in ("id", "key", "uuid", "code")
        )
        if looks_like_key:
            return f"{name}: near-unique key ({metrics['unique_ratio']:.1%}), likely identifier"
    return None


def _leakage_warning(
    name: str,
    values: Sequence[Any],
    target_values: Sequence[Any],
    metrics: dict[str, Any],
    rows: int,
) -> str | None:
    left = _numeric(values)
    right = _numeric(target_values)
    if left.size >= 3 and right.size == left.size and np.std(right) > 0:
        with np.errstate(invalid="ignore", divide="ignore"):
            correlation = float(np.corrcoef(left, right)[0, 1])
        if np.isfinite(correlation) and abs(correlation) > 0.99:
            return f"{name}: |correlation|={correlation:.4f} with target (leakage risk)"

    pairs = [
        (value, target)
        for value, target in zip(values, target_values, strict=False)
        if value is not None and target is not None and str(value) != "" and str(target) != ""
    ]
    if pairs:
        left_text = [str(value).strip().lower() for value, _ in pairs]
        right_text = [str(target).strip().lower() for _, target in pairs]
        agreement = float(np.mean([a == b for a, b in zip(left_text, right_text, strict=False)]))
        if agreement > 0.99:
            return f"{name}: {agreement:.1%} agreement with target (leakage risk)"
        if len(set(left_text)) >= 2 and len(set(right_text)) >= 2:
            matrix = np.zeros((len(set(left_text)), len(set(right_text))), dtype=float)
            row_index = {value: index for index, value in enumerate(sorted(set(left_text)))}
            col_index = {value: index for index, value in enumerate(sorted(set(right_text)))}
            for left_value, right_value in zip(left_text, right_text, strict=False):
                matrix[row_index[left_value], col_index[right_value]] += 1
            if matrix.shape[0] > 1 and matrix.shape[1] > 1 and matrix.sum() > 0:
                chi2 = float(scipy_stats.chi2_contingency(matrix)[0])
                denominator = matrix.sum() * min(matrix.shape[0] - 1, matrix.shape[1] - 1)
                v = float(np.sqrt(chi2 / denominator)) if denominator else 0.0
                if v > 0.99:
                    return f"{name}: Cramer's V={v:.4f} with target (leakage risk)"
    return None


def profile_records(
    rows: Mapping[str, Sequence[Any]],
    target: str | None = None,
    *,
    missing_limit: float = 0.20,
) -> DatasetProfile:
    """Profile a mapping of columns, including modelling-leakage warnings."""
    names = tuple(rows)
    row_count = max((len(values) for values in rows.values()), default=0)
    metrics = {name: _base_metrics(name, rows[name]) for name in names}
    warnings: dict[str, list[str]] = {name: [] for name in names}
    dataset_warnings: list[str] = []

    for name, metric in metrics.items():
        if metric["missing_ratio"] > missing_limit:
            message = f"{name}: {metric['missing_ratio']:.1%} missing values"
            warnings[name].append(message)
            dataset_warnings.append(message)
        structural = _structural_warning(name, metric, row_count)
        if structural:
            warnings[name].append(structural)
            dataset_warnings.append(structural)

    if target and target in rows:
        target_values = rows[target]
        for name in names:
            if name == target:
                continue
            warning = _leakage_warning(name, rows[name], target_values, metrics[name], row_count)
            if warning:
                warnings[name].append(warning)
                dataset_warnings.append(warning)

    columns = tuple(
        ColumnProfile(**metrics[name], warnings=tuple(warnings[name])) for name in names
    )
    return DatasetProfile(rows=row_count, columns=columns, warnings=tuple(dataset_warnings))


def profile_table(
    source: DuckLake | Mapping[str, Sequence[Any]],
    table_or_target: str | None = None,
    *,
    target: str | None = None,
    missing_limit: float = 0.20,
) -> DatasetProfile:
    """Profile either a registered DuckLake table or an in-memory column mapping."""
    if isinstance(source, DuckLake):
        if table_or_target is None:
            raise ValueError("table name is required when profiling a DuckLake")
        table = table_or_target
        names = tuple(column.name for column in source.schema(table))
        records = source.query(f"SELECT * FROM {quote_identifier(table)}")
        columns = {name: [record.get(name) for record in records] for name in names}
        return profile_records(columns, target, missing_limit=missing_limit)
    effective_target = target or table_or_target
    return profile_records(source, effective_target, missing_limit=missing_limit)
