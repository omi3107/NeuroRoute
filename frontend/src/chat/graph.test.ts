import { describe, expect, it } from "vitest";
import { buildGraph, layers } from "./graph";
import { scenario } from "./mock";
import { initialState, reducer, type Action } from "./reducer";

const ID = "t1";
const ev = (event: string, data: unknown): Action => ({ type: "event", id: ID, event, data });
const sub: Action = { type: "submit", id: ID, appId: "a", question: "q" };
const turn = (acts: Action[]) => [sub, ...acts].reduce(reducer, initialState).turns[ID];
const mock = (q: string, n?: number) => {
  const s = scenario(q);
  if (s === "http500") throw new Error();
  return turn(s.map(([e, d]) => ev(e, d)).slice(0, n));
};
const status = (g: ReturnType<typeof buildGraph>) => Object.fromEntries(g.nodes.map((n) => [n.id, n.status]));

describe("plan graph", () => {
  it("empty before the profile arrives", () => {
    expect(buildGraph(turn([]))).toEqual({ nodes: [], edges: [] });
  });

  it("easy request: estimate -> generate -> check -> Answer, all done", () => {
    const g = buildGraph(mock("hi"));
    expect(status(g)).toEqual({ estimate: "done", "p0:generate": "done", "p0:check": "done", end: "done" });
    expect(g.edges.map((e) => `${e.source}>${e.target}:${e.kind}`).sort()).toEqual([
      "estimate>p0:generate:dep",
      "p0:check>end:end",
      "p0:generate>p0:check:dep",
    ]);
    const end = g.nodes.find((n) => n.id === "end")!;
    expect(end.label).toBe("Answer");
    expect(end.sub).toBe("reliability 0.86");
    expect(g.nodes.find((n) => n.id === "p0:generate")!.sub).toBe("fake-model");
  });

  it("live: pending -> running as node_start arrives", () => {
    const g1 = buildGraph(mock("hi", 4)); // up to plan
    expect(status(g1)).toEqual({ estimate: "done", "p0:generate": "pending", "p0:check": "pending" });
    const g2 = buildGraph(mock("hi", 5)); // node_start generate
    expect(status(g2)["p0:generate"]).toBe("running");
    expect(g2.nodes.find((n) => n.id === "end")).toBeUndefined();
  });

  it("escalation: second column to the right, labelled escalation edge", () => {
    const g = buildGraph(mock("dose"));
    const p0 = g.nodes.filter((n) => n.plan === 0);
    const p1 = g.nodes.filter((n) => n.plan === 1);
    expect(p1.map((n) => n.id)).toEqual(["p1:generate", "p1:verify", "p1:check"]);
    expect(Math.min(...p1.map((n) => n.x))).toBeGreaterThan(Math.max(...p0.map((n) => n.x)));
    const esc = g.edges.filter((e) => e.kind === "escalate");
    expect(esc).toEqual([expect.objectContaining({ source: "p0:check", target: "p1:generate", label: "disagreement" })]);
    expect(g.edges.filter((e) => e.kind === "end").map((e) => e.source)).toEqual(["p1:check"]);
    expect(status(g)["p1:verify"]).toBe("done");
  });

  it("budget stop: end node says Budget stop", () => {
    const g = buildGraph(
      turn([
        ev("profile", { difficulty: "hard", risk: "high", reasons: [] }),
        ev("plan", { nodes: [{ id: "generate", type: "generate", tier: "large", deps: [] }], budget: {}, reasons: [] }),
        ev("node_end", { plan_index: 0, node_id: "generate", type: "generate", cost_usd_est: 0.01, ms: 1, tokens_in: 1, tokens_out: 1 }),
        ev("confidence", { score: 0.3, passed: false, threshold: 0.8, failed_signal: "disagreement", signals: {} }),
        ev("final", { request_id: "r", answer: "x", confidence: 0.3, low_confidence: true, sources: [], trace: { stop: { kind: "budget_stop", reason: "cap" }, totals: { cost_usd_est: 0.01, ms: 1, tokens: { in: 1, out: 1 } } } }),
      ]),
    );
    expect(g.nodes.find((n) => n.id === "end")).toMatchObject({ label: "Budget stop", sub: "reliability 0.30" });
  });

  it("failed step -> failed node; nodes never run after the check -> skipped", () => {
    const g = buildGraph(
      turn([
        ev("profile", { difficulty: "easy", risk: "low", reasons: [] }),
        ev("plan", {
          nodes: [
            { id: "tool", type: "tool", tool: "calculator", deps: [] },
            { id: "retrieve", type: "retrieve", deps: [], optional: true },
            { id: "generate", type: "generate", tier: "small", deps: ["tool", "retrieve"] },
          ],
          budget: {},
          reasons: [],
        }),
        ev("node_end", { plan_index: 0, node_id: "tool", type: "tool", error: "bad input", cost_usd_est: 0, ms: 1, tokens_in: 0, tokens_out: 0 }),
        ev("node_end", { plan_index: 0, node_id: "generate", type: "generate", cost_usd_est: 0, ms: 1, tokens_in: 0, tokens_out: 0 }),
        ev("confidence", { score: 0.9, passed: true, threshold: 0.5, failed_signal: null, signals: {} }),
      ]),
    );
    expect(status(g)).toMatchObject({ "p0:tool": "failed", "p0:retrieve": "skipped", "p0:generate": "done" });
    // two roots side by side, generate one row below them
    const tool = g.nodes.find((n) => n.id === "p0:tool")!;
    const ret = g.nodes.find((n) => n.id === "p0:retrieve")!;
    const gen = g.nodes.find((n) => n.id === "p0:generate")!;
    expect(tool.y).toBe(ret.y);
    expect(tool.x).not.toBe(ret.x);
    expect(gen.y).toBeGreaterThan(tool.y);
    expect(g.edges.filter((e) => e.source === "estimate").map((e) => e.target)).toEqual(["p0:tool", "p0:retrieve"]);
  });

  it("error event: end node Failed, unstarted nodes skipped", () => {
    const g = buildGraph(mock("error"));
    expect(status(g)).toMatchObject({ "p0:generate": "skipped", "p0:check": "skipped", end: "failed" });
  });

  it("layers ignores unknown deps and survives cycles", () => {
    const L = layers([
      { id: "a", deps: ["ghost"] },
      { id: "b", deps: ["c"] },
      { id: "c", deps: ["b"] },
    ]);
    expect(L.get("a")).toBe(0);
    expect(L.has("b") && L.has("c")).toBe(true);
  });
});
