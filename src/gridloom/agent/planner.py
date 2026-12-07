"""Strict parsing of model-proposed DAG documents."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from ..core.dag import AnalysisDag, DagEdge, DagNode


def plan_from_json(payload: str | Mapping[str, Any]) -> AnalysisDag:
    """Validate a JSON DAG document into an immutable AnalysisDag."""
    document: Any = json.loads(payload) if isinstance(payload, str) else payload
    if not isinstance(document, Mapping):
        raise ValueError("DAG document must be an object")
    raw_nodes: Any = document.get("nodes")
    if not isinstance(raw_nodes, Sequence) or isinstance(raw_nodes, (str, bytes)):
        raise ValueError("DAG document must contain a 'nodes' list")
    raw_edges: Any = document.get("edges", [])
    if not isinstance(raw_edges, Sequence) or isinstance(raw_edges, (str, bytes)):
        raise ValueError("'edges' must be a list")

    nodes: list[DagNode] = []
    for position, item in enumerate(raw_nodes):
        if not isinstance(item, Mapping):
            raise ValueError(f"nodes[{position}] must be an object")
        node_id = str(item.get("id", ""))
        op = str(item.get("op", ""))
        if not node_id or not op:
            raise ValueError(f"nodes[{position}] needs 'id' and 'op'")
        params = item.get("params", {})
        if not isinstance(params, Mapping):
            raise ValueError(f"nodes[{position}].params must be an object")
        nodes.append(DagNode(id=node_id, op=op, params=dict(params)))

    edges: list[DagEdge] = []
    for position, item in enumerate(raw_edges):
        if not isinstance(item, Mapping):
            raise ValueError(f"edges[{position}] must be an object")
        edges.append(DagEdge(str(item.get("source", "")), str(item.get("target", ""))))

    dag = AnalysisDag.from_nodes(nodes, edges)
    dag.validate()
    return dag
