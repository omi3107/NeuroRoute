import { describe, expect, it } from "vitest";
import { computeMetrics, largePrice, savingsText } from "./metrics";
import { scenario } from "./mock";
import { initialState, reducer, type Action } from "./reducer";

const ID = "t1";
const P = { inPer1m: 0.33, outPer1m: 0.71 };
const ev = (event: string, data: unknown): Action => ({ type: "event", id: ID, event, data });
const turn = (acts: Action[]) =>
  [{ type: "submit", id: ID, appId: "a", question: "q" } as Action, ...acts].reduce(reducer, initialState).turns[ID];
const mock = (q: string, n?: number) => {
  const s = scenario(q);
  if (s === "http500") throw new Error();
  return turn(s.map(([e, d]) => ev(e, d)).slice(0, n));
};

describe("metrics", () => {
  it("final numbers equal the trace totals", () => {
    const m = computeMetrics(mock("dose"), P);
    expect(m).toMatchObject({
      final: true,
      costUsd: 0.00022,
      ms: 5200,
      tokensIn: 240,
      tokensOut: 160,
      confidence: 0.62,
      lowConfidence: true,
      plans: 2,
      escalations: 1,
      latencyTargetMs: 4000,
    });
  });

  it("always-large baseline = same tokens at large price; savings can be negative", () => {
    const m = computeMetrics(mock("dose"), P);
    const large = (240 * 0.33 + 160 * 0.71) / 1e6;
    expect(m.alwaysLargeUsd).toBeCloseTo(large, 12);
    expect(m.savingsUsd).toBeCloseTo(large - 0.00022, 12);
    expect(savingsText(m)).toMatch(/% more$/); // escalated + verifier cost more than one large call
  });

  it("cheap request shows a positive saving", () => {
    const t = turn([
      ev("final", { request_id: "r", answer: "x", confidence: 0.9, low_confidence: false, sources: [], trace: { totals: { cost_usd_est: 0.00005, ms: 800, tokens: { in: 1000, out: 500 } } } }),
    ]);
    const m = computeMetrics(t, P);
    expect(m.alwaysLargeUsd).toBeCloseTo(0.000685, 9);
    expect(savingsText(m)).toBe("93% cheaper");
  });

  it("live: running sums from steps, latency unknown, confidence from last check", () => {
    const m = computeMetrics(mock("dose", 10), P); // through the first confidence
    expect(m.final).toBe(false);
    expect(m.costUsd).toBeCloseTo(0.00002);
    expect(m.tokensIn).toBe(240);
    expect(m.ms).toBeNull();
    expect(m.confidence).toBe(0.41);
    expect(m.lowConfidence).toBe(true);
  });

  it("nothing yet: zeros, no saving, no confidence", () => {
    const m = computeMetrics(turn([]), P);
    expect(m).toMatchObject({ costUsd: 0, tokensIn: 0, confidence: null, savingsPct: null, latencyTargetMs: null });
    expect(savingsText(m)).toBe("—");
  });

  it("cache hit (zero tokens, zero cost) -> no saving claim", () => {
    const t = turn([ev("final", { request_id: "r", answer: "x", confidence: 0.9, low_confidence: false, sources: [], trace: { totals: { cost_usd_est: 0, ms: 40, tokens: { in: 0, out: 0 } } } })]);
    expect(savingsText(computeMetrics(t, P))).toBe("—");
  });

  it("large price from env, bad values fall back to config default", () => {
    expect(largePrice({})).toEqual({ inPer1m: 0.33, outPer1m: 0.71 });
    expect(largePrice({ VITE_LARGE_PRICE_IN_PER_1M: "0.5", VITE_LARGE_PRICE_OUT_PER_1M: "abc" })).toEqual({ inPer1m: 0.5, outPer1m: 0.71 });
    expect(largePrice({ VITE_LARGE_PRICE_IN_PER_1M: "-1", VITE_LARGE_PRICE_OUT_PER_1M: " " })).toEqual({ inPer1m: 0.33, outPer1m: 0.71 });
  });
});
