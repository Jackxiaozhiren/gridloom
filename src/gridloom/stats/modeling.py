"""Target identification and leakage screening for tabular modeling.

Phase 0 implements deterministic screening rules; Phase 2 adds LightGBM cross
validation and TreeSHAP explanations.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np


def detect_target_kind(values: Sequence[Any]) -> str:
    """Classify a target as binary, multiclass or regression from its values."""
    present = [value for value in values if value is not None]
    if not present:
        raise ValueError("target column has no values")
    numeric = all(
        isinstance(value, (int, float)) and not isinstance(value, bool) for value in present
    )
    unique = len(set(present))
    if not numeric:
        return "binary" if unique == 2 else "multiclass"
    if unique <= 2:
        return "binary"
    if unique <= 10:
        return "multiclass"
    return "regression"


def suspect_leakage(frame: Mapping[str, Sequence[Any]], target: str) -> tuple[str, ...]:
    """Flag identifier-like columns and near-perfect numeric correlations."""
    if target not in frame:
        raise ValueError(f"unknown target column: {target}")
    target_values = np.asarray(frame[target], dtype=float)
    warnings: list[str] = []
    for name, values in frame.items():
        if name == target:
            continue
        lowered = name.lower()
        if any(token in lowered for token in ("id", "uuid", "secret", "hash")):
            warnings.append(f"{name}: identifier-like column name")
            continue
        try:
            numeric = np.asarray(values, dtype=float)
        except (TypeError, ValueError):
            continue
        if np.std(numeric) == 0 or np.std(target_values) == 0:
            continue
        correlation = float(np.corrcoef(numeric, target_values)[0, 1])
        if abs(correlation) > 0.999:
            warnings.append(f"{name}: |correlation|={correlation:.4f} with target")
    return tuple(warnings)
