# ADR-002: Immutable, serialisable analysis DAG

- Status: Accepted
- Date: 2026-12-06

## Context

Natural-language analysis is only useful when users can inspect, edit and
replay it. A chat transcript cannot be diffed, re-executed, or exported as a
standalone script. Hidden state also makes incremental recomputation unsafe.

## Decision

Represent every analysis as an immutable DAG of typed nodes (`AnalysisDag`,
`DagNode`, `DagEdge`). Nodes carry serialisable parameters; edges define data
dependencies. Topological order is computed deterministically, and cycles are
rejected before execution. Export paths compile the same DAG to Python,
notebooks, or a single-file HTML report.

## Consequences

- The browser canvas and the Python engine share one graph schema.
- Downstream nodes can be invalidated and recomputed selectively.
- Model output is validated into the schema before it can reach the engine.
