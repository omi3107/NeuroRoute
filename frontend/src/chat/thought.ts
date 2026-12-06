// "How NeuroRoute thought": turns a Turn into an ordered list of explained steps
// (T-08.02). Pure, so the strip shows exactly what the trace says.

import type { Turn } from "./reducer";
import type { Step } from "./types";

export type ThoughtState = "running" | "done" | "failed" | "ok" | "warn";

export type ThoughtItem = {
  key: string;
  kind: "pre" | "estimate" | "plan" | "step" | "confidence" | "escalate" | "stop";
  label: string;
  detail?: string;
  costUsd?: number;
  ms?: number;
  state: ThoughtState;
};

export const RELIABILITY_NOTE = "reliability score 0-1, not a probability (not yet calibrated)";

const pct = (x: number) => x.toFixed(2);

function nodeLabel(n: { id: string; tier?: string | null; tool?: string | null }): string {
  if (n.tool) return `${n.id} (${n.tool})`;
  return n.tier ? `${n.id} (${n.tier})` : n.id;
}

function stepItem(s: Step, i: number): ThoughtItem {
  const tokens = s.tokens_in || s.tokens_out ? `${s.tokens_in}→${s.tokens_out} tokens` : "";
  const model = s.model_id ? `${s.model_id}${s.provider ? ` via ${s.provider}` : ""}` : "";
  const label =
    s.type === "judge" ? "Judge model re-checked the estimate" : s.type === "stt" ? "Speech to text" : `Ran ${s.node_id}`;
  return {
    key: `step:${s.plan_index}:${s.node_id}:${i}`,
    kind: s.plan_index < 0 ? "pre" : "step",
    label,
    detail: s.error ? `error: ${s.error}` : [model, tokens].filter(Boolean).join(" · ") || undefined,
    costUsd: s.cost_usd_est,
    ms: s.ms,
    state: s.error ? "failed" : "done",
  };
}

export function thoughtItems(t: Turn): ThoughtItem[] {
  const out: ThoughtItem[] = [];
  t.steps.forEach((s, i) => s.plan_index < 0 && out.push(stepItem(s, i))); // stt, judge, cache lookup

  if (t.profile) {
    const p = t.profile;
    out.push({
      key: "estimate",
      kind: "estimate",
      label: `Estimated: ${p.difficulty} ${p.task}, ${p.risk} risk (complexity ${pct(p.complexity_score)})`,
      detail: p.reasons?.length ? p.reasons.join("; ") : undefined,
      state: "done",
    });
  }

  t.plans.forEach((plan, pi) => {
    const route = plan.nodes.map(nodeLabel).join(" → ");
    out.push({
      key: `plan:${pi}`,
      kind: "plan",
      label: pi === 0 ? `Plan: ${route}` : `New plan #${pi + 1}: ${route}`,
      detail: plan.reasons?.length ? plan.reasons.join("; ") : undefined,
      state: "done",
    });
    t.steps.forEach((s, i) => s.plan_index === pi && out.push(stepItem(s, i)));
    for (const k of t.running) {
      if (!k.startsWith(`${pi}:`)) continue;
      const id = k.slice(k.indexOf(":") + 1);
      const node = plan.nodes.find((n) => n.id === id);
      out.push({ key: `run:${k}`, kind: "step", label: `Running ${node ? nodeLabel(node) : id}…`, state: "running" });
    }
    const c = t.confidences[pi];
    if (c) {
      out.push({
        key: `conf:${pi}`,
        kind: "confidence",
        label: `Reliability ${pct(c.score)} (pass mark ${pct(c.threshold)}) — ${c.passed ? "passed" : "below pass mark"}`,
        detail: c.failed_signal ? `weakest signal: ${c.failed_signal.replace(/_/g, " ")}` : undefined,
        state: c.passed ? "ok" : "warn",
      });
    }
    const e = t.escalations.find((x) => x.from_plan === pi);
    if (e) {
      out.push({
        key: `esc:${pi}`,
        kind: "escalate",
        label: `Escalated: ${e.reason}`,
        detail: e.failed_signal ? `because of ${e.failed_signal.replace(/_/g, " ")}` : undefined,
        state: "warn",
      });
    }
  });

  const stop = t.final?.trace?.stop;
  if (stop?.reason) {
    out.push({
      key: "stop",
      kind: "stop",
      label: stop.kind === "budget_stop" ? `Stopped by budget: ${stop.reason}` : `Stopped: ${stop.reason}`,
      state: stop.kind === "budget_stop" ? "warn" : "ok",
    });
  }
  return out;
}

/** Strip header summary: step count, cost and time from the trace. */
export function thoughtSummary(t: Turn): { steps: number; costUsd: number; ms: number; escalations: number } {
  const tot = t.final?.trace?.totals;
  const cost = tot ? tot.cost_usd_est : t.steps.reduce((a, s) => a + (s.cost_usd_est || 0), 0);
  const ms = tot ? tot.ms : t.steps.reduce((a, s) => a + (s.ms || 0), 0);
  return { steps: t.steps.length, costUsd: cost, ms, escalations: t.escalations.length };
}

export function formatCost(usd: number): string {
  if (!usd) return "$0";
  return usd < 0.001 ? `$${usd.toFixed(5)}` : `$${usd.toFixed(4)}`;
}

export function formatMs(ms: number): string {
  if (!ms) return "0 ms";
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
}
