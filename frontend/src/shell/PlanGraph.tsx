import "@xyflow/react/dist/style.css";
import { Background, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { memo, useMemo } from "react";
import { buildGraph, type GNode, type NodeStatus } from "../chat/graph";
import type { Turn } from "../chat/reducer";
import { cn } from "../lib/cn";

const STATUS: Record<NodeStatus, string> = {
  pending: "border-line bg-card text-muted",
  running: "border-accent bg-accent/15 text-fg shadow-[0_0_16px_rgba(109,94,252,0.55)] animate-pulse",
  done: "border-ok/60 bg-ok/10 text-fg",
  failed: "border-bad/70 bg-bad/15 text-fg",
  skipped: "border-dashed border-line bg-transparent text-muted opacity-60",
};

type FlowNode = Node<{ g: GNode }, "nr">;

const NrNode = memo(function NrNode({ data }: NodeProps<FlowNode>) {
  const g = data.g;
  return (
    <div
      className={cn(
        "w-[130px] rounded-lg border px-2 py-1.5 text-center text-xs transition-colors",
        STATUS[g.status],
        g.kind !== "node" && "rounded-full",
        g.kind === "end" && g.label === "Budget stop" && "border-warn/70 bg-warn/10",
      )}
      title={`${g.label}${g.sub ? ` — ${g.sub}` : ""} (${g.status})`}
    >
      <Handle type="target" position={Position.Top} className="!h-1 !w-1 !border-0 !bg-line" />
      <div className="truncate font-medium">{g.label}</div>
      {g.sub && <div className="truncate text-[10px] text-muted">{g.sub}</div>}
      <Handle type="source" position={Position.Bottom} className="!h-1 !w-1 !border-0 !bg-line" />
    </div>
  );
});

const nodeTypes = { nr: NrNode };

export function PlanGraph({ turn }: { turn?: Turn }) {
  const { nodes, edges } = useMemo(() => {
    const g = turn ? buildGraph(turn) : { nodes: [], edges: [] };
    const nodes: FlowNode[] = g.nodes.map((n) => ({
      id: n.id,
      type: "nr",
      position: { x: n.x, y: n.y },
      data: { g: n },
      draggable: false,
      connectable: false,
    }));
    const edges: Edge[] = g.edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: e.label,
      animated: e.kind === "escalate",
      type: e.kind === "escalate" ? "smoothstep" : "default",
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14 },
      style: e.kind === "escalate" ? { stroke: "#f59e0b", strokeDasharray: "5 4" } : { stroke: "#4b5263" },
      labelStyle: { fill: "#f59e0b", fontSize: 10 },
      labelBgStyle: { fill: "#11141b" },
    }));
    return { nodes, edges };
  }, [turn]);

  if (!nodes.length) {
    return (
      <div className="grid h-full place-items-center text-center text-sm text-muted">
        {turn ? "Estimating…" : "Send a message to see the route"}
      </div>
    );
  }
  return (
    <ReactFlow
      // Re-fit when the shape changes (new plan column, end node).
      key={`${turn?.id}:${turn?.plans.length}:${nodes.length}`}
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={{ padding: 0.15, maxZoom: 1.1 }}
      colorMode="dark"
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      proOptions={{ hideAttribution: true }}
      minZoom={0.3}
      style={{ background: "transparent" }}
    >
      <Background gap={18} size={1} color="#1d2230" />
    </ReactFlow>
  );
}

export const LEGEND: [NodeStatus, string][] = [
  ["pending", "bg-line"],
  ["running", "bg-accent"],
  ["done", "bg-ok"],
  ["failed", "bg-bad"],
  ["skipped", "border border-dashed border-muted"],
];
