import { describe, expect, it } from "vitest";
import type { Turn } from "../chat/reducer";
import { modelLabel } from "./modelLabel";

const base = (over: Partial<Turn> = {}): Turn =>
  ({
    id: "t1", appId: "support_bot", question: "q", status: "streaming", plans: [], running: [], steps: [],
    confidences: [], escalations: [], sources: [], unknownEvents: [], eventCount: 1, ...over,
  }) as Turn;

const step = (model: string | null, provider = "groq", pi = 0) =>
  ({ plan_index: pi, node_id: "generate", type: "llm", tokens_in: 1, tokens_out: 1, cost_usd_est: 0, ms: 1, provider, model_id: model });

describe("modelLabel", () => {
  it("Auto before any request", () => {
    expect(modelLabel(undefined)).toMatchObject({ state: "auto", text: "Auto" });
  });
  it("routing before a node starts", () => {
    expect(modelLabel(base())).toMatchObject({ state: "running", text: "Routing…" });
  });
  it("shows the running node's tier", () => {
    const t = base({ plans: [{ nodes: [{ id: "generate", deps: [], tier: "small" }] }] as never, running: ["0:generate"] });
    expect(modelLabel(t)).toMatchObject({ state: "running", text: "small tier" });
  });
  it("shows a running tool", () => {
    const t = base({ plans: [{ nodes: [{ id: "search", deps: [], tool: "web_search" }] }] as never, running: ["0:search"] });
    expect(modelLabel(t).text).toBe("tool web_search");
  });
  it("final model + provider when done", () => {
    const t = base({ status: "done", steps: [step("gpt-oss-20b"), step(null)] as never });
    expect(modelLabel(t)).toMatchObject({ state: "done", text: "groq · gpt-oss-20b", escalated: false });
  });
  it("flags escalation and uses the latest model", () => {
    const t = base({ status: "done", steps: [step("small-m"), step("large-m", "nvidia", 1)] as never, escalations: [{}] as never });
    const l = modelLabel(t);
    expect(l.text).toBe("nvidia · large-m");
    expect(l.escalated).toBe(true);
    expect(l.title).toContain("after escalation");
  });
  it("error states", () => {
    expect(modelLabel(base({ status: "error" }))).toMatchObject({ state: "error", text: "No model" });
    expect(modelLabel(base({ status: "error", steps: [step("m")] as never })).title).toMatch(/^Failed on/);
  });
});
