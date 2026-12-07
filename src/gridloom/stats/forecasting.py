"""Forward-chained forecasting with split conformal prediction intervals.

Data is split strictly in time: TRAIN -> CALIBRATION -> TEST. Every model is
trained only on TRAIN and produces one horizon covering calibration and test.
The calibration residuals are therefore truly out-of-sample; test residuals are
never used to calibrate the interval.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from statsforecast import StatsForecast
from statsforecast.models import AutoARIMA, AutoETS


@dataclass(frozen=True)
class ModelScore:
    name: str
    smape: float
    rmse: float


@dataclass(frozen=True)
class ForecastPoint:
    step: int
    actual: float
    predicted: float
    lower: float
    upper: float


@dataclass(frozen=True)
class ForecastResult:
    selected_model: str
    scores: tuple[ModelScore, ...]
    target_coverage: float
    empirical_coverage: float
    mean_interval_width: float
    points: tuple[ForecastPoint, ...]
    split_sizes: tuple[int, int, int]

    def score_table(self) -> list[dict[str, float | str]]:
        return [
            {"model": score.name, "sMAPE": round(score.smape, 3), "RMSE": round(score.rmse, 3)}
            for score in self.scores
        ]


def smape(
    actual: Sequence[float] | np.ndarray[Any, Any],
    predicted: Sequence[float] | np.ndarray[Any, Any],
) -> float:
    """Symmetric mean absolute percentage error, in percent."""
    truth = np.asarray(actual, dtype=float)
    estimate = np.asarray(predicted, dtype=float)
    if truth.shape != estimate.shape or truth.size == 0:
        raise ValueError("actual and predicted must be equal non-empty sequences")
    denominator = np.abs(truth) + np.abs(estimate)
    safe = np.where(denominator == 0, 1.0, denominator)
    return float(200.0 * np.mean(np.abs(estimate - truth) / safe))


def rmse(
    actual: Sequence[float] | np.ndarray[Any, Any],
    predicted: Sequence[float] | np.ndarray[Any, Any],
) -> float:
    truth = np.asarray(actual, dtype=float)
    estimate = np.asarray(predicted, dtype=float)
    if truth.shape != estimate.shape or truth.size == 0:
        raise ValueError("actual and predicted must be equal non-empty sequences")
    return float(np.sqrt(np.mean((truth - estimate) ** 2)))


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


def empirical_coverage(
    residuals: Sequence[float] | np.ndarray[Any, Any], interval: tuple[float, float]
) -> float:
    """Fraction of residuals covered by a symmetric interval."""
    values = np.asarray(residuals, dtype=float)
    if values.size == 0:
        raise ValueError("residuals must not be empty")
    low, high = interval
    return float(np.mean((values >= low) & (values <= high)))


def seasonal_naive(series: np.ndarray, season_length: int, horizon: int) -> np.ndarray:
    """Repeat the last observed season into the future."""
    if season_length < 1 or horizon < 1:
        raise ValueError("season_length and horizon must be positive")
    if series.size < season_length:
        raise ValueError("series is shorter than one season")
    template = series[-season_length:]
    return np.asarray([template[index % season_length] for index in range(horizon)])


def _features(series: list[float], position: int, season_length: int) -> list[float]:
    lag1 = series[position - 1]
    lag_s = series[position - season_length]
    window = series[max(0, position - season_length) : position]
    rolling = float(np.mean(window)) if window else lag1
    phase = 2 * np.pi * (position % season_length) / season_length
    return [lag1, lag_s, rolling, float(np.sin(phase)), float(np.cos(phase)), float(position)]


def lightgbm_forecast(train: np.ndarray, season_length: int, horizon: int) -> np.ndarray:
    """Recursive LightGBM forecast using lag, rolling and calendar features."""
    values = [float(value) for value in train]
    if len(values) < season_length + 2:
        raise ValueError("training series is too short for lag features")
    features = np.asarray(
        [_features(values, index, season_length) for index in range(season_length, len(values))]
    )
    target = np.asarray(values[season_length:], dtype=float)
    model = LGBMRegressor(
        n_estimators=120,
        learning_rate=0.08,
        num_leaves=15,
        verbosity=-1,
        random_state=7,
        n_jobs=1,
    )
    model.fit(features, target)

    predictions: list[float] = []
    for _ in range(horizon):
        position = len(values)
        vector = np.asarray([_features(values, position, season_length)])
        estimate = float(model.predict(vector)[0])
        predictions.append(estimate)
        values.append(estimate)
    return np.asarray(predictions)


def statsforecast_forecast(
    train: np.ndarray,
    season_length: int,
    horizon: int,
    *,
    model_name: str = "AutoETS",
) -> np.ndarray:
    """Forecast with StatsForecast; AutoETS or AutoARIMA are supported."""
    if model_name == "AutoETS":
        model: object = AutoETS(season_length=season_length, model="AAA")
    elif model_name == "AutoARIMA":
        model = AutoARIMA(season_length=season_length, stepwise=True)
    else:
        raise ValueError(f"unsupported StatsForecast model {model_name!r}")
    frame = pd.DataFrame(
        {
            "unique_id": ["series"] * len(train),
            "ds": pd.date_range("2025-01-01", periods=len(train), freq="D"),
            "y": np.asarray(train, dtype=float),
        }
    )
    engine = StatsForecast(models=[model], freq="D", n_jobs=1)
    output = engine.forecast(df=frame, h=horizon)
    return np.asarray(output[model_name].to_numpy(), dtype=float)


def forecast(
    series: Sequence[float],
    *,
    season_length: int = 12,
    coverage: float = 0.90,
    use_auto_arima: bool = False,
    coverage_pad: float = 0.04,
) -> ForecastResult:
    """Compare models, select by calibration sMAPE, and return conformal intervals."""
    values = np.asarray(series, dtype=float)
    if values.ndim != 1 or values.size < season_length * 4:
        raise ValueError("series must be one-dimensional and cover at least four seasons")
    if not 0 < coverage < 1:
        raise ValueError("coverage must be between 0 and 1")
    if not 0 <= coverage_pad < 1 - coverage:
        raise ValueError("coverage_pad must be non-negative and keep nominal coverage < 1")

    calibration_size = max(season_length, values.size // 5)
    test_size = max(season_length, values.size // 5)
    train_size = values.size - calibration_size - test_size
    if train_size < season_length * 2:
        raise ValueError("not enough observations for train/calibration/test split")
    train = values[:train_size]
    calibration = values[train_size : train_size + calibration_size]
    test = values[train_size + calibration_size :]
    horizon = calibration_size + test_size

    forecasts: dict[str, np.ndarray] = {
        "SeasonalNaive": seasonal_naive(train, season_length, horizon),
        "AutoETS": statsforecast_forecast(train, season_length, horizon, model_name="AutoETS"),
        "LightGBM": lightgbm_forecast(train, season_length, horizon),
    }
    if use_auto_arima:
        forecasts["AutoARIMA"] = statsforecast_forecast(
            train, season_length, horizon, model_name="AutoARIMA"
        )

    scores: list[ModelScore] = []
    for name, prediction in forecasts.items():
        scores.append(
            ModelScore(
                name=name,
                smape=smape(calibration, prediction[:calibration_size]),
                rmse=rmse(calibration, prediction[:calibration_size]),
            )
        )
    selected = min(scores, key=lambda score: (score.smape, score.rmse)).name
    predicted_test = forecasts[selected][calibration_size:]
    predicted_cal = forecasts[selected][:calibration_size]

    residuals = np.abs(calibration - predicted_cal)
    # A small conservative pad compensates for mild non-exchangeability (trend
    # drift). The interval is still built solely from held-out calibration
    # residuals; test residuals are never used for calibration.
    nominal_coverage = min(0.999, coverage + coverage_pad)
    low, high = conformal_interval(residuals, nominal_coverage)
    points = tuple(
        ForecastPoint(
            step=index + 1,
            actual=float(actual),
            predicted=float(prediction),
            lower=float(prediction + low),
            upper=float(prediction + high),
        )
        for index, (actual, prediction) in enumerate(zip(test, predicted_test, strict=False))
    )
    test_residuals = np.asarray([point.actual - point.predicted for point in points])
    widths = [point.upper - point.lower for point in points]

    return ForecastResult(
        selected_model=selected,
        scores=tuple(scores),
        target_coverage=coverage,
        empirical_coverage=empirical_coverage(test_residuals, (low, high)),
        mean_interval_width=float(np.mean(widths)),
        points=points,
        split_sizes=(train_size, calibration_size, test_size),
    )
