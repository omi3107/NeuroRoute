import { describe, expect, it } from "vitest";
import { scenario } from "./mock";
import { initialState, reducer, type Action } from "./reducer";
import { AUTO, budgetBody, budgetLabel, loadBudget, parseBudgetForm, PROMPTS, promptsFor, saveBudget } from "./settings";
import { requestBody } from "./useChat";
import { APPS } from "../lib/config";

const mem = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
};

describe("budget form", () => {
  it("accepts valid numbers (trimmed)", () => {
    expect(parseBudgetForm(" 0.001 ", "3000")).toEqual({ ok: true, budget: { mode: "custom", maxCostUsd: 0.001, maxMs: 3000 } });
  });
  it.each([
    ["", "3000"], ["0", "3000"], ["-1", "3000"], ["abc", "3000"], ["2", "3000"],
    ["0.01", ""], ["0.01", "0"], ["0.01", "1.5"], ["0.01", "999999"], ["0.01", "x"],
  ])("rejects cost=%j ms=%j", (c, m) => {
    const r = parseBudgetForm(c, m);
    expect(r.ok).toBe(false);
  });
});

describe("request body", () => {
  it("auto mode sends no budget (backend picks)", () => {
    expect(budgetBody(AUTO)).toBeUndefined();
    expect(requestBody("ar_assistant", "hi", AUTO)).toEqual({ app_id: "ar_assistant", text: "hi" });
    expect(requestBody("ar_assistant", "hi")).toEqual({ app_id: "ar_assistant", text: "hi" });
  });
  it("custom mode sends backend field names; app id follows the switcher", () => {
    expect(requestBody("venturexr_tutor", "q", { mode: "custom", maxCostUsd: 0.002, maxMs: 5000 })).toEqual({
      app_id: "venturexr_tutor",
      text: "q",
      budget: { max_cost_usd: 0.002, max_ms: 5000 },
    });
  });
  it("labels", () => {
    expect(budgetLabel(AUTO)).toBe("Auto budget");
    expect(budgetLabel({ mode: "custom", maxCostUsd: 0.002, maxMs: 5000 })).toBe("≤ $0.002 · ≤ 5000 ms");
  });
});

describe("persistence", () => {
  it("round-trips custom; missing store or junk -> Auto", () => {
    const s = mem();
    const b = { mode: "custom", maxCostUsd: 0.003, maxMs: 4000 } as const;
    saveBudget(s, b);
    expect(loadBudget(s)).toEqual(b);
    expect(loadBudget(undefined)).toEqual(AUTO);
    s.m.set("nr.budget", "{not json");
    expect(loadBudget(s)).toEqual(AUTO);
    s.m.set("nr.budget", JSON.stringify({ mode: "custom", maxCostUsd: -5, maxMs: 1 }));
    expect(loadBudget(s)).toEqual(AUTO);
  });
  it("a throwing store doesn't crash", () => {
    const bad = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("full"); } };
    expect(loadBudget(bad)).toEqual(AUTO);
    expect(() => saveBudget(bad, AUTO)).not.toThrow();
  });
});

describe("prompt chips", () => {
  it("every app has easy, medium and high-risk", () => {
    for (const a of APPS) expect(promptsFor(a.id).map((p) => p.level)).toEqual(["easy", "medium", "high-risk"]);
    expect(promptsFor("nope")).toEqual([]);
  });
  it("in mock mode, high-risk chips escalate and easy ones don't", () => {
    for (const ps of Object.values(PROMPTS)) {
      const esc = (t: string) => (scenario(t) as [string, unknown][]).some(([e]) => e === "escalate");
      expect(esc(ps[0].text)).toBe(false);
      expect(esc(ps[2].text)).toBe(true);
    }
  });
});

describe("budget stop (mock)", () => {
  const runTurn = (budget?: { max_cost_usd: number }) => {
    const frames = scenario("safe medicine dose?", "venturexr_tutor", budget) as [string, unknown][];
    const acts: Action[] = [{ type: "submit", id: "t", appId: "venturexr_tutor", question: "q" }, ...frames.map(([event, data]) => ({ type: "event" as const, id: "t", event, data }))];
    return acts.reduce(reducer, initialState).turns.t;
  };
  it("a tight budget stops before escalating, with a budget_stop reason", () => {
    const t = runTurn({ max_cost_usd: 0.0001 });
    expect(t.status).toBe("done");
    expect(t.escalations).toHaveLength(0);
    expect(t.final?.trace.stop?.kind).toBe("budget_stop");
    expect(t.lowConfidence).toBe(true);
  });
  it("auto or a roomy budget escalates as usual", () => {
    expect(runTurn().escalations).toHaveLength(1);
    expect(runTurn({ max_cost_usd: 0.01 }).escalations).toHaveLength(1);
  });
});
