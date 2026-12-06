import { describe, expect, it } from "vitest";
import { splitLabel } from "./logLabel";

describe("splitLabel", () => {
  it("splits verb and query", () => {
    expect(splitLabel("Plan: generate (small) → check")).toEqual({ head: "Plan", query: "generate (small) → check" });
    expect(splitLabel("New plan #2: generate (large)")).toEqual({ head: "New plan #2", query: "generate (large)" });
  });
  it("keeps plain labels whole", () => {
    expect(splitLabel("Ran generate")).toEqual({ head: "Ran generate" });
    expect(splitLabel("Speech to text")).toEqual({ head: "Speech to text" });
  });
  it("only the first colon splits", () => {
    expect(splitLabel("Escalated: reason: x")).toEqual({ head: "Escalated", query: "reason: x" });
  });
  it("a long head is a sentence, not split", () => {
    expect(splitLabel("Reliability 0.62 (pass mark 0.70) — below pass mark: x")).toEqual({ head: "Reliability 0.62 (pass mark 0.70) — below pass mark: x" });
  });
  it("empty query is not split", () => {
    expect(splitLabel("Plan: ")).toEqual({ head: "Plan: " });
  });
});
