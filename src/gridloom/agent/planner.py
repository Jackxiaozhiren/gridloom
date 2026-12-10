"""Strict Pydantic planner: natural language -> validated atomic DAG nodes.

The model may only emit JSON matching the schema below. Free text, unknown ops
and loose parameters are rejected before anything reaches the engine.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..core.dag import AnalysisDag, DagEdge, DagNode
from ..errors import LLMError
from .llm_client import LLMClient

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


class NodeBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    rationale: str | None = None


class SqlNode(NodeBase):
    op: Literal["sql"] = "sql"
    kind: Literal["aggregate", "clean"]
    sql: str = Field(min_length=1)


class HypothesisNode(NodeBase):
    op: Literal["hypothesis"] = "hypothesis"
    group_column: str = Field(min_length=1)
    value_column: str = Field(min_length=1)
    method: Literal["auto", "t", "mannwhitney", "chi2"] = "auto"


class ForecastNode(NodeBase):
    op: Literal["forecast"] = "forecast"
    target: str = Field(min_length=1)
    season_length: int = Field(default=12, ge=1)
    coverage: float = Field(default=0.9, gt=0, lt=1)


class ModelNode(NodeBase):
    op: Literal["model"] = "model"
    target: str = Field(min_length=1)
    task: Literal["auto", "binary", "multiclass", "regression"] = "auto"


PlanNode = Annotated[
    SqlNode | HypothesisNode | ForecastNode | ModelNode,
    Field(discriminator="op"),
]


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)


class PlanDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nodes: list[PlanNode] = Field(min_length=1)
    edges: list[Edge] = Field(default_factory=list)
    rationale: str | None = None


PROMPT_SCHEMA = """Return JSON only, matching this schema:
{"nodes":[{"id":"...","op":"sql|hypothesis|forecast|model", ...}],
 "edges":[{"source":"id","target":"id"}],"rationale":"..."}
- sql: requires kind='aggregate' or 'clean' and a read-only SELECT sql string.
- hypothesis: requires group_column and value_column.
- forecast: requires target, season_length, coverage.
- model: requires target and task.
No prose, no code fences, no free-form code."""


@dataclass(frozen=True)
class PlanResult:
    dag: AnalysisDag
    rationale: str | None
    provider: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "nodes": [
                {"id": node.id, "op": node.op, "params": dict(node.params), "code": node.code}
                for node in self.dag.nodes
            ],
            "edges": [{"source": edge.source, "target": edge.target} for edge in self.dag.edges],
            "rationale": self.rationale,
            "provider": self.provider,
        }


def _json_object(text: str) -> dict[str, Any]:
    candidate = text.strip()
    fenced = _FENCE.search(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    start, end = candidate.find("{"), candidate.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("planner response was not a JSON object")
    try:
        payload: Any = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMError(f"planner response was not valid JSON: {exc.msg}") from exc
    if not isinstance(payload, dict):
        raise LLMError("planner response was not a JSON object")
    return payload


def plan_from_json(payload: str | dict[str, Any]) -> AnalysisDag:
    """Validate a model document into an immutable, executable DAG."""
    document = _json_object(payload) if isinstance(payload, str) else payload
    try:
        spec = PlanDocument.model_validate(document)
    except ValidationError as exc:
        raise LLMError(f"planner schema validation failed: {exc}") from exc

    nodes: list[DagNode] = []
    for item in spec.nodes:
        data = item.model_dump(mode="json")
        node_id = str(data.pop("id"))
        op = str(data.pop("op"))
        data.pop("rationale", None)
        code = str(data.pop("sql", "")) if op == "sql" else json.dumps(data, sort_keys=True)
        if op == "sql":
            data["sql"] = code
        nodes.append(DagNode(id=node_id, op=op, params=data, code=code))

    edges = tuple(DagEdge(edge.source, edge.target) for edge in spec.edges)
    dag = AnalysisDag.from_nodes(nodes, edges)
    dag.validate()
    return dag


def plan(question: str, client: LLMClient, *, provider: str = "unknown") -> PlanResult:
    """Ask the client for a DAG and validate it, with one bounded repair round."""
    if not question.strip():
        raise LLMError("question must not be empty")
    prompt = f"Question: {question.strip()}\n\n{PROMPT_SCHEMA}"
    first = client.complete(prompt)
    try:
        dag = plan_from_json(first)
        rationale = _json_object(first).get("rationale")
    except LLMError as exc:
        repair = client.complete(
            f"{prompt}\n\nPrevious response failed validation: {exc}\nReturn corrected JSON only."
        )
        try:
            dag = plan_from_json(repair)
            rationale = _json_object(repair).get("rationale")
        except LLMError as second:
            raise LLMError(f"model produced an unusable DAG after repair: {second}") from second
    return PlanResult(dag, rationale if isinstance(rationale, str) else None, provider)
