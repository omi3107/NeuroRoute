import { describe, expect, it } from "vitest";
import bundled from "./report.json";
import { calibrationPoints, comparisons, costAccuracyPoints, fairSaving, label, summary, parseReport, savingsLines, tableRows, type Report } from "./data";

const row = (system: string, accuracy: number, cost: number) => ({
  system, items: 10, scored: 9, correct: 5, accuracy, cost_usd_est: cost * 10, cost_per_item: cost, p50_ms: 1500, p95_ms: 4000, escalation_rate: 0.25, errors: 1,
});
const rep: Report = {
  name: "t",
  split: "test",
  table: [row("neuroroute", 0.5, 0.0002), row("fixed_a", 0.6, 0.0004)],
  savings: { fixed_a: { vs: "fixed_a", saving_pct: 50, accuracy_delta: -0.1 }, fixed_b: { vs: "fixed_b", saving_pct: -12.34, accuracy_delta: 0 } },
  calibration: {
    system: "neuroroute", n: 9, ece: 0.2, status: "not calibrated", note: "n",
    buckets: [
      { lo: 0, hi: 0.1, n: 0, mean_confidence: null, accuracy: null },
      { lo: 0.9, hi: 1, n: 9, mean_confidence: 0.95, accuracy: 0.5556 },
    ],
  },
};

describe("benchmarks data mapping", () => {
  it("bundled report parses (shows the committed run)", () => {
    const r = parseReport(bundled);
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.report.split).toBe("test");
  });

  it("rejects broken reports with a message", () => {
    expect(parseReport(null).ok).toBe(false);
    expect(parseReport({ name: "x", split: "test", table: [] }).ok).toBe(false);
    expect(parseReport({ name: "x", split: "test", table: [{ system: "a" }] }).ok).toBe(false);
  });

  it("scatter points: $ per 1k requests and accuracy %", () => {
    expect(costAccuracyPoints(rep)).toEqual([
      { system: "neuroroute", name: "NeuroRoute", costPer1k: 0.2, accuracyPct: 50 },
      { system: "fixed_a", name: "Fixed A (always large)", costPer1k: 0.4, accuracyPct: 60 },
    ]);
  });

  it("calibration drops empty buckets", () => {
    expect(calibrationPoints(rep)).toEqual([{ range: "0.9–1.0", confidencePct: 95, accuracyPct: 55.6, n: 9 }]);
    expect(calibrationPoints({ ...rep, calibration: undefined })).toEqual([]);
  });

  it("savings wording is honest about losses", () => {
    expect(savingsLines(rep)).toEqual([
      "vs Fixed A (always large): 50% cheaper, -10 pts accuracy",
      "vs Fixed B (always small): 12.3% more expensive, same accuracy",
    ]);
  });

  it("table rows show unscored items and seconds", () => {
    expect(tableRows(rep)[0]).toEqual({
      system: "NeuroRoute", accuracy: "50%", correct: "5/9 (1 unscored)", costPerItem: "$0.00020", fairCostPerItem: "—", p50: "1.5 s", p95: "4.0 s", escalation: "25%", errors: "1",
    });
  });

  it("fair cost: saving vs the re-priced fixed system", () => {
    const fr: Report = { ...rep, fair_cost: { fixed_a: { tier_model: "big", fallback_items: 3, fair_cost_per_item: 0.00025 }, fixed_b: { tier_model: "s", fallback_items: 0, fair_cost_per_item: 0.0001 } } };
    expect(fairSaving(fr, "fixed_a")).toEqual({ pct: 20, fairPerItem: 0.00025, fallbackItems: 3, tierModel: "big" });
    expect(fairSaving(fr, "fixed_b")).toBeNull(); // no fallbacks: raw cost is already fair
    expect(fairSaving(rep, "fixed_a")).toBeNull(); // old reports have no fair cost
    expect(tableRows(fr)[1].fairCostPerItem).toBe("$0.00025");
  });

  it("bundled report: fair cost vs Fixed A is present", () => {
    const r = parseReport(bundled);
    expect(r.ok && fairSaving(r.report, "fixed_a")?.pct).toBeGreaterThan(0);
  });

  it("cards: one number each, fair price when it shows a saving, multiples when dearer", () => {
    const fr: Report = { ...rep, savings: { fixed_a: { vs: "fixed_a", saving_pct: 66.1, accuracy_delta: 0.08 }, fixed_b: { vs: "fixed_b", saving_pct: -218.6, accuracy_delta: 0.128 } },
      fair_cost: { fixed_a: { tier_model: "big", fallback_items: 3, fair_cost_per_item: 0.00034 }, fixed_b: { tier_model: "s", fallback_items: 2, fair_cost_per_item: 0.00001 } } };
    const [a, b] = comparisons(fr);
    expect(a).toMatchObject({ title: "vs Always-large", headline: "41% cheaper", cheaper: true, accuracy: "+8 pts accuracy" });
    expect(a.note).toContain("big");
    expect(b).toMatchObject({ title: "vs Always-small", headline: "~3.2× cost", cheaper: false, accuracy: "+12.8 pts accuracy", note: undefined });
  });

  it("summary only when NeuroRoute beats big on both and small on accuracy", () => {
    const ok: Report = { ...rep, table: [...rep.table, row("fixed_b", 0.4, 0.0001)], savings: { fixed_a: { vs: "fixed_a", saving_pct: 50, accuracy_delta: 0.1 }, fixed_b: { vs: "fixed_b", saving_pct: -100, accuracy_delta: 0.1 } } };
    expect(summary(ok)).toContain("$0.1 per 1,000");
    expect(summary(rep)).toBeNull(); // rep: NeuroRoute less accurate than Fixed A
  });

  it("unknown system names pass through", () => expect(label("fixed_z")).toBe("fixed_z"));
});
