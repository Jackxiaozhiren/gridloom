import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  Position,
  ReactFlow,
  type Edge,
  type Node,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { DagNodeModel, NodeStatus } from "../types";
import { Icon } from "./Icons";

interface Props {
  nodes: DagNodeModel[];
  edges: Array<{ source: string; target: string }>;
  selectedId: string | null;
  onSelect: (id: string) => void;
  onRunSql: (id: string, sql: string) => void;
}

interface NodeData extends Record<string, unknown> {
  model: DagNodeModel;
  selected: boolean;
  draft: string;
  onDraft: (value: string) => void;
  onRun: () => void;
}

const opLabel: Record<string, string> = {
  sql: "SQL aggregation",
  hypothesis: "Hypothesis test",
  forecast: "Conformal forecast",
  model: "LightGBM + SHAP",
};

function AnalysisNode({ data }: { data: NodeData }) {
  const node = data.model;
  const status = (node.status ?? "queued") as NodeStatus;
  return (
    <div className={`dag-node op-${node.op} status-${status} ${data.selected ? "selected" : ""}`}>
      <Handle type="target" position={Position.Left} />
      <div className="dag-node-head">
        <span className="dag-op">{opLabel[node.op] ?? node.op}</span>
        <span className={`status-dot ${status}`} title={status} />
      </div>
      <div className="dag-node-title">{node.id}</div>
      {node.op === "sql" && (
        <>
          {data.selected ? (
            <textarea
              className="sql-editor nodrag"
              value={data.draft}
              spellCheck={false}
              onChange={(event) => data.onDraft(event.target.value)}
            />
          ) : (
            <code className="sql-preview">{node.code.slice(0, 86)}</code>
          )}
        </>
      )}
      {node.op !== "sql" && <code className="sql-preview">{JSON.stringify(node.params).slice(0, 86)}</code>}
      <div className="dag-node-foot">
        <span className="mono muted">
          {node.rows !== undefined ? `${node.rows} rows` : status}
          {node.cached ? " · cached" : ""}
        </span>
        {node.badges?.slice(0, 2).map((badge) => (
          <span className="badge badge-warn" key={badge.kind}>
            {badge.kind}
          </span>
        ))}
      </div>
      {data.selected && node.op === "sql" && (
        <button className="button primary tiny nodrag" onClick={data.onRun}>
          <Icon name="play" size={13} /> Run node
        </button>
      )}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { analysis: AnalysisNode as never };

export function PipelineCanvas({ nodes, edges, selectedId, onSelect, onRunSql }: Props) {
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const flowNodes = useMemo<Node[]>(
    () =>
      nodes.map((model, index) => ({
        id: model.id,
        type: "analysis",
        position: { x: 40 + index * 300, y: index % 2 === 0 ? 36 : 210 },
        data: {
          model,
          selected: selectedId === model.id,
          draft: drafts[model.id] ?? model.code,
          onDraft: (value: string) => setDrafts((state) => ({ ...state, [model.id]: value })),
          onRun: () => onRunSql(model.id, drafts[model.id] ?? model.code),
        } satisfies NodeData,
      })),
    [nodes, selectedId, drafts, onRunSql],
  );
  const flowEdges = useMemo<Edge[]>(
    () =>
      edges.map((edge, index) => ({
        id: `e-${index}`,
        source: edge.source,
        target: edge.target,
        animated: nodes.find((node) => node.id === edge.target)?.status === "running",
      })),
    [edges, nodes],
  );

  return (
    <section className="panel pipeline-panel">
      <header className="panel-head">
        <div>
          <h2>Pipeline</h2>
          <p className="muted">Click a SQL node to edit and recompute downstream work</p>
        </div>
        <span className="mono muted">{nodes.length} nodes</span>
      </header>
      <div className="canvas-wrap">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          onNodeClick={(_event, node) => onSelect(node.id)}
          fitView
          minZoom={0.45}
          maxZoom={1.4}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={18} size={1} />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
    </section>
  );
}
