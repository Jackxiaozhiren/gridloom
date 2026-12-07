"""Pipeline spec parsing and validation.

A spec is a small JSON document:

    {
      "title": "Revenue by region",
      "source": "orders.csv",
      "steps": [
        {"op": "filter", "where": "status == 'paid'"},
        {"op": "aggregate", "group_by": ["region"],
         "metrics": [{"name": "revenue", "agg": "sum", "column": "amount"}]},
        {"op": "sort", "by": "revenue", "desc": true}
      ]
    }

Validation is strict and happens before any data is touched, so error messages
can point at the offending step instead of failing halfway through a run.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ..errors import SpecError
from .ops import AGGREGATES, JOIN_HOWS

TOP_LEVEL_KEYS = {"title", "description", "source", "strict", "steps"}

STEP_KEYS: dict[str, tuple[set[str], set[str]]] = {
    "filter": ({"where"}, {"label"}),
    "select": ({"columns"}, set()),
    "drop": ({"columns"}, set()),
    "rename": ({"columns"}, set()),
    "derive": ({"name", "expr"}, {"label"}),
    "aggregate": ({"metrics"}, {"group_by"}),
    "sort": ({"by"}, {"desc"}),
    "limit": ({"n"}, set()),
    "offset": ({"n"}, set()),
    "distinct": (set(), {"columns"}),
    "join": ({"right", "left_on", "right_on"}, {"how", "suffix"}),
    "pivot": ({"index", "columns", "values"}, {"agg", "fill"}),
}

METRIC_KEYS = {"name", "agg", "column"}


def _as_str(value: Any, field: str, index: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SpecError(f"'{field}' must be a non-empty string", index)
    return value


def _as_int(value: Any, field: str, index: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SpecError(f"'{field}' must be an integer", index)
    return value


def _as_str_list(value: Any, field: str, index: int, *, allow_empty: bool) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise SpecError(f"'{field}' must be a string or a list of strings", index)
    if not allow_empty and not value:
        raise SpecError(f"'{field}' must not be empty", index)
    return list(value)


def _as_mapping(value: Any, field: str, index: int) -> dict[str, str]:
    if not isinstance(value, dict) or not value:
        raise SpecError(f"'{field}' must be a non-empty object of old: new names", index)
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str) or not item.strip():
            raise SpecError(f"'{field}' must map strings to non-empty strings", index)
    return dict(value)


def _as_bool_or_list(value: Any, field: str, index: int) -> bool | list[bool]:
    if isinstance(value, bool):
        return value
    if isinstance(value, list) and all(isinstance(item, bool) for item in value):
        return list(value)
    raise SpecError(f"'{field}' must be a boolean or a list of booleans", index)


def _validate_metrics(value: Any, index: int) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not value:
        raise SpecError("'metrics' must be a non-empty list", index)
    metrics = []
    for position, metric in enumerate(value):
        if not isinstance(metric, dict):
            raise SpecError(f"metrics[{position}] must be an object", index)
        unknown = set(metric) - METRIC_KEYS
        if unknown:
            raise SpecError(
                f"metrics[{position}] has unknown key(s): {', '.join(sorted(unknown))}",
                index,
            )
        agg = metric.get("agg")
        if agg not in AGGREGATES:
            raise SpecError(
                f"metrics[{position}].agg must be one of {', '.join(AGGREGATES)}",
                index,
            )
        if "column" in metric and not isinstance(metric["column"], str):
            raise SpecError(f"metrics[{position}].column must be a string", index)
        if agg != "count" and "column" not in metric:
            raise SpecError(f"metrics[{position}] needs a 'column' for agg {agg!r}", index)
        if "name" in metric and not isinstance(metric["name"], str):
            raise SpecError(f"metrics[{position}].name must be a string", index)
        metrics.append(dict(metric))
    names = [metric.get("name") for metric in metrics if metric.get("name")]
    if len(names) != len(set(names)):
        raise SpecError("metric names must be unique", index)
    return metrics


def _validate_step(step: Any, index: int) -> dict[str, Any]:
    if not isinstance(step, dict):
        raise SpecError("each step must be an object", index)
    op = step.get("op")
    if op not in STEP_KEYS:
        raise SpecError(f"unknown op {op!r}; supported ops: {', '.join(sorted(STEP_KEYS))}", index)
    required, optional = STEP_KEYS[op]
    keys = set(step) - {"op"}
    missing = required - keys
    if missing:
        raise SpecError(f"missing required key(s): {', '.join(sorted(missing))}", index)
    unknown = keys - required - optional
    if unknown:
        raise SpecError(
            f"unknown key(s) for {op!r}: {', '.join(sorted(unknown))}; "
            f"allowed: {', '.join(sorted(required | optional)) or '(none)'}",
            index,
        )

    clean: dict[str, Any] = {"op": op}
    if op == "filter":
        clean["where"] = _as_str(step["where"], "where", index)
    elif op == "select":
        clean["columns"] = _as_str_list(step["columns"], "columns", index, allow_empty=False)
    elif op == "drop":
        clean["columns"] = _as_str_list(step["columns"], "columns", index, allow_empty=False)
    elif op == "rename":
        clean["columns"] = _as_mapping(step["columns"], "columns", index)
    elif op == "derive":
        clean["name"] = _as_str(step["name"], "name", index)
        clean["expr"] = _as_str(step["expr"], "expr", index)
    elif op == "aggregate":
        if "group_by" in step:
            clean["group_by"] = _as_str_list(step["group_by"], "group_by", index, allow_empty=True)
        clean["metrics"] = _validate_metrics(step["metrics"], index)
    elif op == "sort":
        clean["by"] = _as_str_list(step["by"], "by", index, allow_empty=False)
        if "desc" in step:
            desc = _as_bool_or_list(step["desc"], "desc", index)
            if isinstance(desc, list) and len(desc) != len(clean["by"]):
                raise SpecError("'desc' list must match the length of 'by'", index)
            clean["desc"] = desc
    elif op in {"limit", "offset"}:
        count = _as_int(step["n"], "n", index)
        if count < 0:
            raise SpecError("'n' must be >= 0", index)
        clean["n"] = count
    elif op == "distinct":
        if "columns" in step:
            clean["columns"] = _as_str_list(step["columns"], "columns", index, allow_empty=False)
    elif op == "join":
        clean["right"] = _as_str(step["right"], "right", index)
        clean["left_on"] = _as_str_list(step["left_on"], "left_on", index, allow_empty=False)
        clean["right_on"] = _as_str_list(step["right_on"], "right_on", index, allow_empty=False)
        if "how" in step:
            if step["how"] not in JOIN_HOWS:
                raise SpecError(f"'how' must be one of {', '.join(JOIN_HOWS)}", index)
            clean["how"] = step["how"]
        if "suffix" in step:
            suffix = _as_str(step["suffix"], "suffix", index)
            if suffix and not suffix[0].isalnum():
                raise SpecError("'suffix' must start with a letter or digit", index)
            clean["suffix"] = suffix
    elif op == "pivot":
        clean["index"] = _as_str_list(step["index"], "index", index, allow_empty=False)
        clean["columns"] = _as_str(step["columns"], "columns", index)
        clean["values"] = _as_str(step["values"], "values", index)
        if "agg" in step:
            if step["agg"] not in AGGREGATES:
                raise SpecError(f"'agg' must be one of {', '.join(AGGREGATES)}", index)
            clean["agg"] = step["agg"]
        if "fill" in step:
            clean["fill"] = step["fill"]
    if "label" in step:
        clean["label"] = _as_str(step["label"], "label", index)
    return clean


@dataclass(frozen=True)
class PipelineSpec:
    steps: tuple[dict[str, Any], ...]
    source: str | None = None
    title: str | None = None
    description: str | None = None
    strict: bool = False

    def describe(self) -> list[str]:
        lines: list[str] = []
        for step in self.steps:
            op = step["op"]
            if op == "filter":
                lines.append(f"filter rows where {step['where']}")
            elif op == "select":
                lines.append(f"keep columns {', '.join(step['columns'])}")
            elif op == "drop":
                lines.append(f"drop columns {', '.join(step['columns'])}")
            elif op == "rename":
                pairs = ", ".join(f"{a} -> {b}" for a, b in step["columns"].items())
                lines.append(f"rename {pairs}")
            elif op == "derive":
                lines.append(f"derive {step['name']} = {step['expr']}")
            elif op == "aggregate":
                metrics = ", ".join(
                    f"{metric.get('name') or metric['agg']}({metric.get('column', '*')})"
                    for metric in step["metrics"]
                )
                grouped = ", ".join(step.get("group_by") or []) or "whole table"
                lines.append(f"aggregate {metrics} grouped by {grouped}")
            elif op == "sort":
                direction = "desc" if step.get("desc") is True else "asc"
                lines.append(f"sort by {', '.join(step['by'])} ({direction})")
            elif op == "limit":
                lines.append(f"keep first {step['n']} rows")
            elif op == "offset":
                lines.append(f"skip first {step['n']} rows")
            elif op == "distinct":
                scope = ", ".join(step.get("columns") or []) or "all columns"
                lines.append(f"deduplicate on {scope}")
            elif op == "join":
                how = step.get("how", "left")
                lines.append(
                    f"{how} join {step['right']} on "
                    f"{', '.join(step['left_on'])} = {', '.join(step['right_on'])}"
                )
            elif op == "pivot":
                lines.append(
                    f"pivot {step['values']} by {step['columns']} around {', '.join(step['index'])}"
                )
        return lines

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"steps": [dict(step) for step in self.steps]}
        if self.source:
            payload["source"] = self.source
        if self.title:
            payload["title"] = self.title
        if self.description:
            payload["description"] = self.description
        if self.strict:
            payload["strict"] = True
        return payload


def _load_json(raw: str | bytes) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SpecError(
            f"spec is not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})"
        ) from exc


def parse_spec(raw: Mapping[str, Any] | str | bytes | Iterable[dict[str, Any]]) -> PipelineSpec:
    """Validate a raw spec document and return a frozen representation."""
    if isinstance(raw, (str, bytes)):
        raw = _load_json(raw)
    if isinstance(raw, Mapping):
        unknown = set(raw) - TOP_LEVEL_KEYS
        if unknown:
            raise SpecError(
                f"unknown top-level key(s): {', '.join(sorted(unknown))}; "
                f"allowed: {', '.join(sorted(TOP_LEVEL_KEYS))}; "
                "note: pass a bare list for a steps-only spec"
            )
        document = dict(raw)
        steps = document.get("steps")
        if steps is None:
            raise SpecError("spec must contain a 'steps' list")
    elif isinstance(raw, Iterable):
        document = {}
        steps = list(raw)
    else:
        raise SpecError("spec must be an object or a list of steps")

    if not isinstance(steps, list):
        raise SpecError("'steps' must be a list")

    clean_steps = tuple(_validate_step(step, index) for index, step in enumerate(steps))

    source = document.get("source")
    if source is not None and (not isinstance(source, str) or not source.strip()):
        raise SpecError("'source' must be a non-empty string when provided")
    title = document.get("title")
    if title is not None and not isinstance(title, str):
        raise SpecError("'title' must be a string")
    description = document.get("description")
    if description is not None and not isinstance(description, str):
        raise SpecError("'description' must be a string")
    strict = document.get("strict", False)
    if not isinstance(strict, bool):
        raise SpecError("'strict' must be a boolean")

    return PipelineSpec(
        steps=clean_steps,
        source=source,
        title=title,
        description=description,
        strict=strict,
    )
