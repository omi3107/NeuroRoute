import { describe, expect, it } from "vitest";
import bundled from "./report.json";
import { calibrationPoints, costAccuracyPoints, label, parseReport, savingsLines, tableRows, type Report } from "./data";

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
      system: "NeuroRoute", accuracy: "50%", correct: "5/9 (1 unscored)", costPerItem: "$0.00020", p50: "1.5 s", p95: "4.0 s", escalation: "25%", errors: "1",
    });
  });

  it("unknown system names pass through", () => expect(label("fixed_z")).toBe("fixed_z"));
});
