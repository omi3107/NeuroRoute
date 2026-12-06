import "@xyflow/react/dist/style.css";
import { RiCheckLine, RiCloseLine, RiLoader4Line, RiSkipForwardLine, RiTimeLine } from "@remixicon/react";
import { Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow, useReactFlow, useStore, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { memo, useEffect, useMemo } from "react";
import { cx } from "@/utils/cx";
import { buildGraph, type GNode, type NodeStatus } from "../chat/graph";
import type { Turn } from "../chat/reducer";
import type { Theme } from "../lib/theme";

// Status -> node look, all BoardUI tokens so both themes work.
const STATUS: Record<NodeStatus, string> = {
  pending: "border-border-button-default bg-background-primary-default text-text-secondary",
  running: "nr-running border-accent-500 bg-accent-50 text-text-primary dark:bg-accent-950",
  done: "border-green-500/70 bg-status-lime-background/60 text-text-primary",
  failed: "border-red-500/80 bg-status-rose-background text-text-primary",
  skipped: "border-dashed border-border-button-hover bg-transparent text-text-secondary opacity-70",
};
const ICON = { pending: RiTimeLine, running: RiLoader4Line, done: RiCheckLine, failed: RiCloseLine, skipped: RiSkipForwardLine };
const ICON_TONE: Record<NodeStatus, string> = {
  pending: "text-foreground-icon-secondary",
  running: "animate-spin text-accent-500 motion-reduce:animate-none",
  done: "text-green-600 dark:text-green-400",
  failed: "text-red-600 dark:text-red-400",
  skipped: "text-foreground-icon-secondary",
};

type FlowNode = Node<{ g: GNode }, "nr">;

const NrNode = memo(function NrNode({ data }: NodeProps<FlowNode>) {
  const g = data.g;
  const Icon = ICON[g.status];
  const budget = g.kind === "end" && g.label === "Budget stop";
  return (
    <div
      className={cx(
        "w-[136px] rounded-xl border px-2.5 py-1.5 shadow-xs transition-colors",
        STATUS[g.status],
        g.kind !== "node" && "rounded-full text-center",
        budget && "border-yellow-500/80 bg-status-yellow-background",
      )}
      title={`${g.label}${g.sub ? ` — ${g.sub}` : ""} (${g.status})`}
    >
      <Handle type="target" position={Position.Top} className="!size-1 !min-h-0 !min-w-0 !border-0 !bg-transparent" />
      <div className={cx("flex items-center gap-1.5", g.kind !== "node" && "justify-center")}>
        <Icon className={cx("size-3.5 shrink-0", ICON_TONE[g.status])} aria-hidden />
        <span className="truncate text-caption-1-semibold">{g.label}</span>
      </div>
      {g.sub && <div className="truncate text-caption-2-regular text-text-secondary">{g.sub}</div>}
      <Handle type="source" position={Position.Bottom} className="!size-1 !min-h-0 !min-w-0 !border-0 !bg-transparent" />
    </div>
  );
});

const nodeTypes = { nr: NrNode };
const FIT = { padding: 0.22, maxZoom: 1.6 };

/** Re-fit when the panel is dragged wider, expanded, or the window resizes. */
function AutoFit() {
  const { fitView } = useReactFlow();
  const w = useStore((s) => s.width);
  const h = useStore((s) => s.height);
  useEffect(() => {
    if (w && h) void fitView(FIT);
  }, [w, h, fitView]);
  return null;
}

export function PlanGraph({ turn, theme }: { turn?: Turn; theme: Theme }) {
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
    const edges: Edge[] = g.edges.map((e) => {
      const esc = e.kind === "escalate";
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        label: e.label,
        animated: esc,
        type: esc ? "smoothstep" : "default",
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: esc ? "var(--color-yellow-500)" : "var(--color-neutral-400)" },
        style: esc ? { stroke: "var(--color-yellow-500)", strokeWidth: 1.75, strokeDasharray: "5 4" } : { stroke: "var(--color-neutral-400)", strokeWidth: 1.5 },
        labelStyle: { fill: "var(--color-status-yellow-text)", fontSize: 11, fontWeight: 600 },
        labelBgStyle: { fill: "var(--color-background-primary-default)" },
        labelBgPadding: [6, 3] as [number, number],
        labelBgBorderRadius: 6,
      };
    });
    return { nodes, edges };
  }, [turn]);

  if (!nodes.length) return null;
  return (
    <ReactFlow
      // Re-fit when the shape changes (new plan column, end node).
      key={`${turn?.id}:${turn?.plans.length}:${nodes.length}`}
      className="nr-flow"
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      fitViewOptions={FIT}
      colorMode={theme}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable={false}
      proOptions={{ hideAttribution: true }}
      minZoom={0.3}
      style={{ background: "transparent" }}
    >
      <Background variant={BackgroundVariant.Dots} gap={18} size={1.2} color="var(--color-border-button-hover)" />
      <Controls showInteractive={false} position="top-right" />
      <AutoFit />
    </ReactFlow>
  );
}

export const LEGEND: [NodeStatus, string][] = [
  ["pending", "bg-neutral-300 dark:bg-neutral-600"],
  ["running", "bg-accent-500"],
  ["done", "bg-green-500"],
  ["failed", "bg-red-500"],
  ["skipped", "border border-dashed border-neutral-400"],
];
