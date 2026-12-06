// Plan graph state (T-08.03): pure Turn -> nodes + edges with status and layout.
// The React Flow view only draws this, so the logic is tested without a browser.
//
// Layout: one column per plan (escalations add a column to the right). Inside a
// column, nodes go top-down by dependency depth. An "estimate" node sits on top,
// an end node ("Answer" / "Budget stop" / "Failed") below the last plan.

import type { Turn } from "./reducer";
import { nodeKey } from "./reducer";

export type NodeStatus = "pending" | "running" | "done" | "failed" | "skipped";

export type GNode = {
  id: string;
  kind: "estimate" | "node" | "end";
  label: string;
  sub?: string; // model / tier / tool
  status: NodeStatus;
  plan?: number;
  x: number;
  y: number;
};

export type GEdge = {
  id: string;
  source: string;
  target: string;
  kind: "dep" | "escalate" | "end";
  label?: string;
};

export type Graph = { nodes: GNode[]; edges: GEdge[] };

export const COL_W = 180;
export const ROW_H = 90;
const SLOT_W = 150;

const gid = (plan: number, id: string) => `p${plan}:${id}`;

/** Longest-path depth of each node from the plan's roots (unknown deps ignored; cycles cut). */
export function layers(nodes: { id: string; deps: string[] }[]): Map<string, number> {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    if (memo.has(id)) return memo.get(id)!;
    if (visiting.has(id)) return 0; // cycle guard: bad data must not hang the UI
    visiting.add(id);
    const deps = (byId.get(id)?.deps ?? []).filter((d) => byId.has(d));
    const d = deps.length ? Math.max(...deps.map(depth)) + 1 : 0;
    visiting.delete(id);
    memo.set(id, d);
    return d;
  };
  nodes.forEach((n) => depth(n.id));
  return memo;
}

export function buildGraph(t: Turn): Graph {
  const nodes: GNode[] = [];
  const edges: GEdge[] = [];
  if (!t.profile && !t.plans.length) return { nodes, edges };

  const ended = t.status === "done" || t.status === "error";
  const judge = t.steps.find((s) => s.plan_index < 0 && s.type === "judge");
  if (t.profile) {
    nodes.push({
      id: "estimate",
      kind: "estimate",
      label: "Estimate",
      sub: `${t.profile.difficulty} · ${t.profile.risk} risk${judge ? " · judged" : ""}`,
      status: "done",
      x: 0,
      y: 0,
    });
  }

  let colX = 0;
  let maxY = 0;
  let prevSinks: string[] = t.profile ? ["estimate"] : [];
  t.plans.forEach((plan, pi) => {
    const L = layers(plan.nodes);
    const width = new Map<number, number>();
    plan.nodes.forEach((n) => width.set(L.get(n.id)!, (width.get(L.get(n.id)!) ?? 0) + 1));
    const cols = Math.max(1, ...width.values());
    const slot = new Map<number, number>();
    const planDone = ended || t.confidences.length > pi; // check finished -> nodes that never ran were skipped

    for (const n of plan.nodes) {
      const layer = L.get(n.id)!;
      const i = slot.get(layer) ?? 0;
      slot.set(layer, i + 1);
      const w = width.get(layer)!;
      const step = [...t.steps].reverse().find((s) => s.plan_index === pi && s.node_id === n.id);
      const status: NodeStatus = t.running.includes(nodeKey(pi, n.id))
        ? "running"
        : step
          ? step.error
            ? "failed"
            : "done"
          : planDone
            ? "skipped"
            : "pending";
      const y = (layer + 1) * ROW_H;
      maxY = Math.max(maxY, y);
      nodes.push({
        id: gid(pi, n.id),
        kind: "node",
        label: n.id,
        sub: step?.model_id ?? (n.tool ? n.tool : n.tier ?? undefined) ?? undefined,
        status,
        plan: pi,
        x: colX + (i - (w - 1) / 2) * SLOT_W + ((cols - 1) * SLOT_W) / 2,
        y,
      });
      for (const d of n.deps) {
        if (plan.nodes.some((m) => m.id === d)) {
          edges.push({ id: `e:${gid(pi, d)}>${gid(pi, n.id)}`, source: gid(pi, d), target: gid(pi, n.id), kind: "dep" });
        }
      }
    }

    // Link from the previous column: estimate -> roots of plan 0, or an escalation edge.
    const roots = plan.nodes.filter((n) => L.get(n.id) === 0).map((n) => gid(pi, n.id));
    const esc = t.escalations.find((e) => e.to_plan === pi);
    for (const src of prevSinks) {
      for (const r of roots) {
        edges.push(
          pi === 0
            ? { id: `e:${src}>${r}`, source: src, target: r, kind: "dep" }
            : { id: `x:${src}>${r}`, source: src, target: r, kind: "escalate", label: esc?.failed_signal?.replace(/_/g, " ") ?? "escalate" },
        );
      }
    }
    const depended = new Set(plan.nodes.flatMap((n) => n.deps));
    prevSinks = plan.nodes.filter((n) => !depended.has(n.id)).map((n) => gid(pi, n.id));
    colX += cols * SLOT_W + (COL_W - SLOT_W);
  });

  if (ended && prevSinks.length && t.plans.length) {
    const stop = t.final?.trace?.stop;
    const budget = stop?.kind === "budget_stop";
    const failed = t.status === "error";
    const last = nodes.filter((n) => n.plan === t.plans.length - 1);
    const x = last.reduce((a, n) => a + n.x, 0) / Math.max(1, last.length);
    nodes.push({
      id: "end",
      kind: "end",
      label: failed ? "Failed" : budget ? "Budget stop" : "Answer",
      sub: failed ? undefined : t.confidence !== undefined ? `reliability ${t.confidence.toFixed(2)}` : undefined,
      status: failed ? "failed" : "done",
      x,
      y: maxY + ROW_H,
    });
    for (const s of prevSinks) edges.push({ id: `e:${s}>end`, source: s, target: "end", kind: "end" });
  }

  // Centre the estimate node over plan 0.
  const p0 = nodes.filter((n) => n.plan === 0);
  const est = nodes.find((n) => n.id === "estimate");
  if (est && p0.length) est.x = p0.reduce((a, n) => a + n.x, 0) / p0.length;
  return { nodes, edges };
}
