"""Immutable analysis DAG with content-addressed incremental recomputation.

Every node has a deterministic content hash derived from its operation, code,
parameters and the hashes of its upstream nodes. A cache keyed by that hash
therefore lets unchanged nodes hit cache while a changed node and *only* its
downstream descendants are re-executed.

The graph itself is immutable: edits produce new DagNode/AnalysisDag instances,
which is what makes the cache safe to share across browser and server sessions.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

NodeHandler = Callable[[str, str, Mapping[str, object], Mapping[str, object]], object]


@dataclass(frozen=True)
class DagNode:
    id: str
    op: str
    params: Mapping[str, object] = field(default_factory=dict)
    code: str = ""

    def with_params(self, params: Mapping[str, object]) -> DagNode:
        return DagNode(id=self.id, op=self.op, params=dict(params), code=self.code)

    def with_code(self, code: str) -> DagNode:
        return DagNode(id=self.id, op=self.op, params=dict(self.params), code=code)

    def content_hash(self, upstream_hashes: Mapping[str, str]) -> str:
        """Hash this node plus its upstream node hashes (dependency-aware)."""
        payload = {
            "id": self.id,
            "op": self.op,
            "code": self.code,
            "params": dict(self.params),
            "upstream": dict(sorted(upstream_hashes.items())),
        }
        encoded = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DagEdge:
    source: str
    target: str


@dataclass(frozen=True)
class AnalysisDag:
    nodes: tuple[DagNode, ...]
    edges: tuple[DagEdge, ...] = ()

    def node_ids(self) -> tuple[str, ...]:
        return tuple(node.id for node in self.nodes)

    def node(self, node_id: str) -> DagNode:
        for node in self.nodes:
            if node.id == node_id:
                return node
        raise KeyError(f"unknown node: {node_id}")

    def with_node(self, node: DagNode) -> AnalysisDag:
        nodes = tuple(node if item.id == node.id else item for item in self.nodes)
        if not any(item.id == node.id for item in self.nodes):
            raise KeyError(f"unknown node: {node.id}")
        return AnalysisDag(nodes, self.edges)

    def validate(self) -> None:
        ids = self.node_ids()
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate node ids in DAG")
        known = set(ids)
        for edge in self.edges:
            if edge.source not in known or edge.target not in known:
                raise ValueError(f"edge references unknown node: {edge.source} -> {edge.target}")
        self.topo_order()

    def topo_order(self) -> tuple[str, ...]:
        """Return node ids in dependency-first order; raise on cycles."""
        ids = self.node_ids()
        indegree = {node_id: 0 for node_id in ids}
        outgoing: dict[str, list[str]] = {node_id: [] for node_id in ids}
        for edge in self.edges:
            indegree[edge.target] += 1
            outgoing[edge.source].append(edge.target)

        ready = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
        ordered: list[str] = []
        while ready:
            node_id = ready.pop(0)
            ordered.append(node_id)
            for target in outgoing[node_id]:
                indegree[target] -= 1
                if indegree[target] == 0:
                    ready.append(target)
            ready.sort()
        if len(ordered) != len(ids):
            raise ValueError("DAG contains a cycle")
        return tuple(ordered)

    def upstream(self, node_id: str) -> tuple[str, ...]:
        return tuple(edge.source for edge in self.edges if edge.target == node_id)

    def hashes(self) -> dict[str, str]:
        """Compute content hashes for all nodes in topological order."""
        result: dict[str, str] = {}
        for node_id in self.topo_order():
            upstream = {key: result[key] for key in self.upstream(node_id)}
            result[node_id] = self.node(node_id).content_hash(upstream)
        return result

    @classmethod
    def from_nodes(cls, nodes: Sequence[DagNode], edges: Sequence[DagEdge] = ()) -> AnalysisDag:
        return cls(tuple(nodes), tuple(edges))


class DagCache:
    """In-memory content-addressed cache shared between executions."""

    def __init__(self) -> None:
        self._values: dict[str, object] = {}

    def get(self, digest: str) -> tuple[bool, object]:
        if digest in self._values:
            return True, self._values[digest]
        return False, None

    def put(self, digest: str, value: object) -> None:
        self._values[digest] = value

    def clear(self) -> None:
        self._values.clear()

    def __len__(self) -> int:
        return len(self._values)


@dataclass(frozen=True)
class DagExecution:
    values: Mapping[str, object]
    cache_hits: tuple[str, ...]
    executed: tuple[str, ...]
    execution_counts: Mapping[str, int]
    hashes: Mapping[str, str]


class DagExecutor:
    """Execute a DAG with node-level content caching and call accounting."""

    def __init__(self, cache: DagCache | None = None) -> None:
        self.cache = cache if cache is not None else DagCache()
        self._counts: dict[str, int] = defaultdict(int)

    @property
    def execution_counts(self) -> dict[str, int]:
        return dict(self._counts)

    def execute(self, dag: AnalysisDag, handler: NodeHandler) -> DagExecution:
        dag.validate()
        hashes = dag.hashes()
        values: dict[str, object] = {}
        hits: list[str] = []
        executed: list[str] = []

        for node_id in dag.topo_order():
            digest = hashes[node_id]
            cached, value = self.cache.get(digest)
            if cached:
                hits.append(node_id)
                values[node_id] = value
                continue
            node = dag.node(node_id)
            inputs = {key: values[key] for key in dag.upstream(node_id)}
            result = handler(node_id, node.op, node.params, inputs)
            self.cache.put(digest, result)
            values[node_id] = result
            executed.append(node_id)
            self._counts[node_id] += 1

        return DagExecution(
            values=values,
            cache_hits=tuple(hits),
            executed=tuple(executed),
            execution_counts=self.execution_counts,
            hashes=hashes,
        )
