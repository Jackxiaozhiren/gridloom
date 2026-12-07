"""Optional natural-language planning on top of the deterministic engine.

The model never touches data directly. It returns a candidate spec, which is
validated by :func:`gridloom.engine.spec.parse_spec` exactly like a hand-written
one. If validation fails we give the model one chance to repair its output;
after that the error is surfaced to the user.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import Settings
from ..engine.spec import PipelineSpec, parse_spec
from ..engine.table import Table, is_missing
from ..errors import GridloomError, LLMError

MAX_SAMPLE_ROWS = 4
MAX_SAMPLE_VALUE = 40
MAX_COLUMNS_IN_PROMPT = 40

SYSTEM_PROMPT = """You translate questions about a table into a strict JSON
pipeline spec. Reply with JSON only, no prose, no code fences.

Spec shape:
{"steps": [ ... ], "rationale": "one sentence"}

Allowed ops (use only these keys):
- {"op":"filter","where":"<expression>"}
- {"op":"select","columns":["a","b"]}
- {"op":"drop","columns":["a"]}
- {"op":"rename","columns":{"old":"new"}}
- {"op":"derive","name":"total","expr":"<expression>"}
- {"op":"aggregate","group_by":["a"],"metrics":[{"name":"revenue","agg":"sum","column":"amount"}]}
- {"op":"sort","by":"revenue","desc":true}
- {"op":"limit","n":10}
- {"op":"offset","n":5}
- {"op":"distinct","columns":["a"]}
- {"op":"pivot","index":["a"],"columns":"status","values":"amount","agg":"sum"}
- {"op":"join","right":"regions.csv","left_on":"region","right_on":"region","how":"left"}

Aggregates: sum, avg, min, max, median, std, count, count_distinct, first, last.

Expression rules: reference columns by bare name; string literals use single
quotes; available functions are abs, coalesce, concat, contains, date, date_diff,
day, endswith, float, iff, int, is_null, len, lower, max, min, month, replace,
round, startswith, str, strip, substr, title, upper, year. Nulls propagate, so
guard with coalesce(x, 0) when computing arithmetic on optional columns.

Never include a "source" key. Rows already come from the user's dataset."""

REPAIR_PROMPT = (
    "The spec you returned failed validation with this error:\n{error}\n\n"
    "Return a corrected spec as JSON only."
)


@dataclass
class PlanResult:
    spec: PipelineSpec
    rationale: str | None
    provider: str
    model: str
    latency_ms: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "spec": self.spec.to_dict(),
            "rationale": self.rationale,
            "provider": self.provider,
            "model": self.model,
            "latency_ms": round(self.latency_ms, 3),
        }


def _clip(value: Any) -> str:
    if is_missing(value):
        return "null"
    text = str(value)
    if len(text) <= MAX_SAMPLE_VALUE:
        return text
    return text[: MAX_SAMPLE_VALUE - 1] + "…"


def describe_table(table: Table) -> str:
    lines = ["Columns (name: type):"]
    for profile in table.profile()[:MAX_COLUMNS_IN_PROMPT]:
        lines.append(f"- {profile['name']}: {profile['dtype']}")
    if table.rows:
        samples = []
        for row in table.rows[:MAX_SAMPLE_ROWS]:
            samples.append({name: _clip(row.get(name)) for name in table.columns})
        lines.append("")
        lines.append("Sample rows (JSON, values clipped):")
        lines.append(json.dumps(samples, ensure_ascii=False))
    lines.append("")
    lines.append(f"Row count: {len(table)}")
    return "\n".join(lines)


def build_messages(
    question: str, table: Table, *, repair: str | None = None
) -> list[dict[str, str]]:
    content = describe_table(table) + "\n\nQuestion: " + question.strip()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": content},
    ]
    if repair:
        messages.append({"role": "user", "content": REPAIR_PROMPT.format(error=repair)})
    return messages


def chat_completion(
    messages: Sequence[dict[str, str]], settings: Settings, *, max_tokens: int | None = None
) -> str:
    endpoint = settings.chat_endpoint
    if not endpoint:
        raise LLMError(
            "no language model is configured; set GRIDLOOM_LLM_PROVIDER to "
            "openai, ollama or compatible"
        )
    headers = {"Content-Type": "application/json"}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    payload = {
        "model": settings.llm_model,
        "messages": list(messages),
        "temperature": 0,
        "max_tokens": max_tokens or settings.llm_max_tokens,
    }
    try:
        with httpx.Client(timeout=settings.llm_timeout) as client:
            response = client.post(endpoint, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise LLMError(f"language model timed out after {settings.llm_timeout:g}s") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"cannot reach the language model: {exc}") from exc

    if response.status_code >= 400:
        detail = response.text.strip()[:300]
        raise LLMError(f"language model returned HTTP {response.status_code}: {detail}")
    try:
        body = response.json()
        content = body["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LLMError("language model response did not match the chat schema") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError("language model returned an empty answer")
    return content


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of a model answer."""
    candidate = text.strip()
    fenced = _FENCE_RE.search(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise LLMError("language model did not return a JSON object")
    snippet = candidate[start : end + 1]
    try:
        payload = json.loads(snippet)
    except json.JSONDecodeError as exc:
        raise LLMError(f"language model returned invalid JSON: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise LLMError("language model returned JSON that is not an object")
    payload.pop("source", None)
    return payload


def plan(question: str, table: Table, settings: Settings) -> PlanResult:
    """Ask the configured model for a spec and validate it."""
    if not question or not question.strip():
        raise LLMError("question must not be empty")
    if not settings.llm_ready:
        raise LLMError(
            "no language model is configured; set GRIDLOOM_LLM_PROVIDER and, for "
            "hosted providers, GRIDLOOM_API_KEY"
        )

    started = time.perf_counter()
    messages = build_messages(question, table)
    answer = chat_completion(messages, settings)
    rationale: str | None = None
    try:
        payload = extract_json(answer)
        rationale = payload.pop("rationale", None)
        spec = parse_spec(payload)
    except (LLMError, GridloomError) as exc:
        messages = build_messages(question, table, repair=str(exc))
        answer = chat_completion(messages, settings)
        payload = extract_json(answer)
        rationale = payload.pop("rationale", None) or "repaired after a failed first attempt"
        try:
            spec = parse_spec(payload)
        except GridloomError as second:
            raise LLMError(f"model produced an unusable spec: {second}") from second

    latency = (time.perf_counter() - started) * 1000
    return PlanResult(
        spec=spec,
        rationale=rationale if isinstance(rationale, str) else None,
        provider=settings.llm_provider,
        model=settings.llm_model,
        latency_ms=latency,
    )
