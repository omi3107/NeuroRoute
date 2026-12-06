import { describe, expect, it } from "vitest";
import { scenario } from "./mock";
import { initialState, reducer, type Action } from "./reducer";
import { formatCost, formatMs, thoughtItems, thoughtSummary } from "./thought";

const ID = "t1";
const ev = (event: string, data: unknown): Action => ({ type: "event", id: ID, event, data });
const turnAfter = (q: string, n?: number) => {
  const s = scenario(q);
  if (s === "http500") throw new Error();
  const acts = [{ type: "submit", id: ID, appId: "support_bot", question: q } as Action, ...s.map(([e, d]) => ev(e, d))];
  return acts.slice(0, n === undefined ? undefined : n + 1).reduce(reducer, initialState).turns[ID];
};

describe("thought strip data", () => {
  it("normal run: estimate, plan, steps, confidence, stop — in order", () => {
    const items = thoughtItems(turnAfter("hi"));
    expect(items.map((i) => i.kind)).toEqual(["estimate", "plan", "step", "step", "confidence", "stop"]);
    expect(items[0].label).toBe("Estimated: easy qa, low risk (complexity 0.30)");
    expect(items[0].detail).toBe("short factual question");
    expect(items[1].label).toBe("Plan: generate (small) → check");
    expect(items[1].detail).toBe("start with the small tier");
    expect(items[2]).toMatchObject({ label: "Ran generate", costUsd: 0.00002, ms: 900, state: "done" });
    expect(items[2].detail).toBe("fake-model via fake · 120→80 tokens");
    expect(items[4]).toMatchObject({ state: "ok", label: "Reliability 0.86 (pass mark 0.70) — passed" });
    expect(items[5].label).toBe("Stopped: confidence passed");
  });

  it("escalation: failed check, escalation with reason, second plan's steps", () => {
    const items = thoughtItems(turnAfter("dose"));
    const kinds = items.map((i) => i.kind);
    expect(kinds).toEqual([
      "estimate", "plan", "step", "step", "confidence", "escalate",
      "plan", "step", "step", "step", "confidence", "stop",
    ]);
    expect(items[4]).toMatchObject({ state: "warn", detail: "weakest signal: disagreement" });
    expect(items[5].label).toMatch(/^Escalated: two answers disagreed/);
    expect(items[6].label).toBe("New plan #2: generate (large) → verify (large) → check");
  });

  it("costs and time in the summary match the trace totals", () => {
    const t = turnAfter("dose");
    expect(thoughtSummary(t)).toEqual({ steps: 5, costUsd: 0.00022, ms: 5200, escalations: 1 });
    // step costs add up to the trace total
    const sum = thoughtItems(t).reduce((a, i) => a + (i.kind === "step" ? i.costUsd ?? 0 : 0), 0);
    expect(sum).toBeCloseTo(0.00022, 9);
  });

  it("live: running node shows as a running item; summary sums steps so far", () => {
    const t = turnAfter("hi", 5); // up to node_start generate
    const items = thoughtItems(t);
    expect(items[items.length - 1]).toMatchObject({ state: "running", label: "Running generate (small)…" });
    expect(thoughtSummary(t)).toEqual({ steps: 0, costUsd: 0, ms: 0, escalations: 0 });
  });

  it("pre-plan steps (judge, stt) come first; failed steps are flagged", () => {
    const acts: Action[] = [
      { type: "submit", id: ID, appId: "a", question: "q" },
      ev("node_end", { plan_index: -1, node_id: "judge", type: "judge", tokens_in: 5, tokens_out: 2, cost_usd_est: 0.00001, ms: 300 }),
      ev("profile", { task: "qa", complexity_score: 0.5, difficulty: "medium", risk: "high", reasons: [] }),
      ev("plan", { nodes: [{ id: "tool", type: "tool", tool: "calculator", deps: [] }], budget: {}, reasons: [] }),
      ev("node_end", { plan_index: 0, node_id: "tool", type: "tool", tokens_in: 0, tokens_out: 0, cost_usd_est: 0, ms: 3, error: "bad expression" }),
    ];
    const items = thoughtItems(acts.reduce(reducer, initialState).turns[ID]);
    expect(items[0]).toMatchObject({ kind: "pre", label: "Judge model re-checked the estimate" });
    expect(items[1].detail).toBeUndefined(); // no reasons -> no detail line
    expect(items[2].label).toBe("Plan: tool (calculator)");
    expect(items[3]).toMatchObject({ state: "failed", detail: "error: bad expression" });
  });

  it("budget stop is shown as a warning", () => {
    const t = [
      { type: "submit", id: ID, appId: "a", question: "q" } as Action,
      ev("final", { request_id: "r", answer: "x", confidence: 0.3, low_confidence: true, sources: [], trace: { stop: { kind: "budget_stop", reason: "cost cap reached" }, totals: { cost_usd_est: 0.01, ms: 9000, tokens: { in: 1, out: 1 } } } }),
    ].reduce(reducer, initialState).turns[ID];
    expect(thoughtItems(t)).toEqual([expect.objectContaining({ label: "Stopped by budget: cost cap reached", state: "warn" })]);
  });

  it("error turn keeps the steps it got", () => {
    const items = thoughtItems(turnAfter("error"));
    expect(items.map((i) => i.kind)).toEqual(["estimate", "plan"]); // running cleared on error
  });

  it("formatting", () => {
    expect(formatCost(0)).toBe("$0");
    expect(formatCost(0.00031)).toBe("$0.00031");
    expect(formatCost(0.0042)).toBe("$0.0042");
    expect(formatMs(850.4)).toBe("850 ms");
    expect(formatMs(5200)).toBe("5.2 s");
  });
});
