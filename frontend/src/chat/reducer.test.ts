import { describe, expect, it } from "vitest";
import { scenario } from "./mock";
import { detailText, initialState, isBusy, reducer, type Action, type ChatState } from "./reducer";
import { confidenceBand, liveTotals, stageLabel, WAKING_TEXT } from "./selectors";

const ID = "t1";
const submit = (q = "hello", id = ID): Action => ({ type: "submit", id, appId: "support_bot", question: q });
const ev = (event: string, data: unknown, id = ID): Action => ({ type: "event", id, event, data });
const run = (actions: Action[], from: ChatState = initialState) => actions.reduce(reducer, from);
const events = (q: string) => {
  const s = scenario(q);
  if (s === "http500") throw new Error("not a stream");
  return s.map(([e, d]) => ev(e, d));
};

describe("reducer: normal sequence", () => {
  it("submit -> events -> final gives a done turn with answer and steps", () => {
    const s = run([submit("reset password"), ...events("reset password"), { type: "stream_end", id: ID }]);
    const t = s.turns[ID];
    expect(t.status).toBe("done");
    expect(t.answer).toContain("reset your password");
    expect(t.confidence).toBeCloseTo(0.86);
    expect(t.lowConfidence).toBe(false);
    expect(t.plans).toHaveLength(1);
    expect(t.steps.map((x) => x.node_id)).toEqual(["generate", "check"]);
    expect(t.running).toEqual([]);
    expect(t.app?.app_id).toBe("support_bot");
    expect(isBusy(s)).toBe(false);
    expect(stageLabel(t)).toBe("Done");
  });

  it("tracks running nodes between node_start and node_end", () => {
    const s = run([submit(), ...events("hi").slice(0, 5)]);
    expect(s.turns[ID].running).toEqual(["0:generate"]);
    expect(stageLabel(s.turns[ID])).toBe("Running generate…");
    expect(isBusy(s)).toBe(true);
  });

  it("live totals add up steps before final; final totals win after", () => {
    const evs = events("hi");
    const mid = run([submit(), ...evs.slice(0, 6)]);
    expect(liveTotals(mid.turns[ID]).cost).toBeCloseTo(0.0003);
    expect(liveTotals(mid.turns[ID]).tokensIn).toBe(120);
    const end = run([submit(), ...evs]);
    expect(liveTotals(end.turns[ID]).ms).toBe(1400);
  });
});

describe("reducer: escalation sequence", () => {
  it("records the escalation, the second plan and a low-confidence final", () => {
    const s = run([submit("dose"), ...events("dose")]);
    const t = s.turns[ID];
    expect(t.status).toBe("done");
    expect(t.plans).toHaveLength(2);
    expect(t.escalations).toEqual([expect.objectContaining({ from_plan: 0, to_plan: 1, failed_signal: "disagreement" })]);
    expect(t.confidences.map((c) => c.passed)).toEqual([false, false]);
    expect(t.steps.filter((x) => x.plan_index === 1).map((x) => x.node_id)).toEqual(["generate", "verify", "check"]);
    expect(t.lowConfidence).toBe(true);
    expect(confidenceBand(t.confidence!, t.lowConfidence)).toBe("low");
  });

  it("shows 'Escalating' between the escalate event and the next plan", () => {
    const evs = events("dose");
    const i = evs.findIndex((a) => a.type === "event" && a.event === "escalate");
    const t = run([submit(), ...evs.slice(0, i + 1)]).turns[ID];
    expect(stageLabel(t)).toMatch(/^Escalating: two answers disagreed/);
  });
});

describe("reducer: errors and drops", () => {
  it("error event ends the turn with the joined detail and request id", () => {
    const t = run([submit("error"), ...events("error")]).turns[ID];
    expect(t.status).toBe("error");
    expect(t.error).toEqual({ message: "small: provider timeout; fallback: rate limited", retryable: true, requestId: "req_mock_err" });
    expect(t.running).toEqual([]);
  });

  it("stream closing without final/error = connection lost, retryable", () => {
    const t = run([submit("drop"), ...events("drop"), { type: "stream_end", id: ID }]).turns[ID];
    expect(t.status).toBe("error");
    expect(t.error?.message).toMatch(/Connection lost/);
    expect(t.error?.retryable).toBe(true);
  });

  it("stream_end after final changes nothing", () => {
    const a = run([submit(), ...events("hi")]);
    expect(reducer(a, { type: "stream_end", id: ID })).toBe(a);
  });

  it("fail (HTTP / network) before any event ends the turn", () => {
    const t = run([submit(), { type: "fail", id: ID, message: "Not allowed (401)", retryable: false }]).turns[ID];
    expect(t.status).toBe("error");
    expect(t.error).toEqual({ message: "Not allowed (401)", retryable: false });
  });

  it("retry resets the failed turn and keeps its question; events then flow again", () => {
    let s = run([submit("drop"), ...events("drop"), { type: "stream_end", id: ID }]);
    s = reducer(s, { type: "retry", id: ID });
    const t = s.turns[ID];
    expect(t.status).toBe("connecting");
    expect(t.question).toBe("drop");
    expect(t.plans).toEqual([]);
    expect(t.error).toBeUndefined();
    expect(s.order).toEqual([ID]);
    s = run(events("hi"), s);
    expect(s.turns[ID].status).toBe("done");
  });

  it("retry is ignored for a turn that did not fail", () => {
    const s = run([submit(), ...events("hi")]);
    expect(reducer(s, { type: "retry", id: ID })).toBe(s);
  });

  it("detailText handles string, list, FastAPI 422 list and objects", () => {
    expect(detailText("boom")).toBe("boom");
    expect(detailText(["a", "b"])).toBe("a; b");
    expect(detailText([{ msg: "field required", loc: ["body"] }])).toBe("field required");
    expect(detailText({ x: 1 })).toBe('{"x":1}');
    expect(detailText(null)).toBe("unknown error");
    expect(detailText("")).toBe("unknown error");
  });
});

describe("reducer: robustness", () => {
  it("cold start: waking only from connecting; first event switches to streaming", () => {
    let s = run([submit(), { type: "waking", id: ID }]);
    expect(s.turns[ID].status).toBe("waking");
    expect(stageLabel(s.turns[ID])).toBe(WAKING_TEXT);
    s = reducer(s, ev("app", { app_id: "support_bot" }));
    expect(s.turns[ID].status).toBe("streaming");
    expect(reducer(s, { type: "waking", id: ID })).toBe(s); // late timer: no flip back
  });

  it("unknown event types are recorded, not fatal", () => {
    const t = run([submit(), ev("brand_new_event", { a: 1 }), ...events("hi")]).turns[ID];
    expect(t.unknownEvents).toEqual(["brand_new_event"]);
    expect(t.status).toBe("done");
  });

  it("known event with unreadable payload (bad JSON -> undefined) is skipped", () => {
    const t = run([submit(), ev("plan", undefined), ev("node_end", "oops")]).turns[ID];
    expect(t.plans).toEqual([]);
    expect(t.steps).toEqual([]);
    expect(t.unknownEvents).toEqual(["plan", "node_end"]);
    expect(t.status).toBe("streaming");
  });

  it("events after final are ignored (no state change)", () => {
    const s = run([submit(), ...events("hi")]);
    expect(reducer(s, ev("error", { detail: "late" }))).toBe(s);
    expect(reducer(s, ev("plan", { nodes: [] }))).toBe(s);
  });

  it("events for an unknown turn id are ignored", () => {
    const s = run([submit()]);
    expect(reducer(s, ev("final", { answer: "x" }, "nope"))).toBe(s);
  });

  it("double submit: a second send while busy is ignored; same id twice too", () => {
    const s = run([submit("one")]);
    expect(reducer(s, submit("two", "t2"))).toBe(s);
    const done = run([submit("one"), ...events("hi")]);
    expect(reducer(done, submit("again", ID))).toBe(done); // id reuse
    expect(reducer(done, submit("two", "t2")).order).toEqual([ID, "t2"]);
  });

  it("empty / whitespace question is ignored; question is trimmed", () => {
    expect(reducer(initialState, submit("   "))).toBe(initialState);
    expect(run([submit("  hi  ")]).turns[ID].question).toBe("hi");
  });

  it("empty answer and missing sources don't crash", () => {
    const t = run([submit(), ev("final", { request_id: "r", answer: "", confidence: 0.9, low_confidence: false, trace: { totals: { cost_usd_est: 0, ms: 1, tokens: { in: 0, out: 0 } } } })]).turns[ID];
    expect(t.status).toBe("done");
    expect(t.answer).toBe("");
    expect(t.sources).toEqual([]);
  });

  it("very long answer is kept whole", () => {
    const long = "x".repeat(200_000);
    const t = run([submit(), ev("final", { request_id: "r", answer: long, confidence: 0.9, low_confidence: false, sources: [], trace: { totals: { cost_usd_est: 0, ms: 1, tokens: { in: 0, out: 0 } } } })]).turns[ID];
    expect(t.answer).toHaveLength(200_000);
  });

  it("duplicate node_start doesn't double-count running", () => {
    const n = { plan_index: 0, id: "generate", type: "generate", deps: [] };
    expect(run([submit(), ev("node_start", n), ev("node_start", n)]).turns[ID].running).toEqual(["0:generate"]);
  });

  it("node_end without node_start (judge / stt steps) is recorded", () => {
    const t = run([submit(), ev("node_end", { plan_index: -1, node_id: "judge", type: "judge", tokens_in: 1, tokens_out: 1, cost_usd_est: 0, ms: 1 })]).turns[ID];
    expect(t.steps).toHaveLength(1);
    expect(t.running).toEqual([]);
  });

  it("clear is refused while busy, empties the chat otherwise", () => {
    const busy = run([submit()]);
    expect(reducer(busy, { type: "clear" })).toBe(busy);
    expect(reducer(run([submit(), ...events("hi")]), { type: "clear" })).toEqual(initialState);
  });

  it("confidence bands", () => {
    expect(confidenceBand(0.9, false)).toBe("high");
    expect(confidenceBand(0.6, false)).toBe("medium");
    expect(confidenceBand(0.4, false)).toBe("low");
    expect(confidenceBand(0.95, true)).toBe("low");
  });
});
