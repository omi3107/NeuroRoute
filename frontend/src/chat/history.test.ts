import { describe, expect, it } from "vitest";
import { lastTurnId, MAX_CHATS, remove, titleOf, upsert, type History } from "./history";
import { scenario } from "./mock";
import { initialState, reducer, type Action, type ChatState } from "./reducer";

const chat = (q: string, id = "t1", from: ChatState = initialState, finish = true) => {
  const frames = finish ? (scenario(q) as [string, unknown][]) : [];
  const acts: Action[] = [{ type: "submit", id, appId: "support_bot", question: q }, ...frames.map(([event, data]) => ({ type: "event" as const, id, event, data }))];
  return acts.reduce(reducer, from);
};

describe("history", () => {
  it("saves a finished chat with its first question as title", () => {
    const s = chat("reset my password");
    const h = upsert([], "c1", "support_bot", s, 5);
    expect(h).toEqual([{ id: "c1", title: "reset my password", appId: "support_bot", state: s, updatedAt: 5 }]);
  });

  it("skips empty and still-streaming chats", () => {
    expect(upsert([], "c1", "a", initialState)).toEqual([]);
    expect(upsert([], "c1", "a", chat("hi", "t1", initialState, false))).toEqual([]);
  });

  it("updating moves the chat to the top; same state is a no-op", () => {
    const a = chat("first");
    let h: History = upsert([], "a", "x", a, 1);
    h = upsert(h, "b", "x", chat("second"), 2);
    expect(h.map((c) => c.id)).toEqual(["b", "a"]);
    expect(upsert(h, "b", "x", h[0].state, 9)).toBe(h);
    const a2 = chat("follow-up", "t2", a);
    h = upsert(h, "a", "x", a2, 3);
    expect(h.map((c) => c.id)).toEqual(["a", "b"]);
    expect(h[0].state.order).toHaveLength(2);
    expect(h[0].title).toBe("first");
  });

  it("caps the list, long titles are cut, remove works", () => {
    let h: History = [];
    for (let i = 0; i < MAX_CHATS + 3; i++) h = upsert(h, `c${i}`, "x", chat(`q${i}`), i);
    expect(h).toHaveLength(MAX_CHATS);
    expect(h[0].id).toBe(`c${MAX_CHATS + 2}`);
    expect(titleOf(chat("a ".repeat(100)))).toMatch(/…$/);
    expect(titleOf(chat("a ".repeat(100))).length).toBe(48);
    expect(remove(h, h[0].id)).toHaveLength(MAX_CHATS - 1);
  });
});

describe("reducer: load (switching history items)", () => {
  it("restores answer and graph data of the saved chat", () => {
    const saved = chat("safe medicine dose?");
    const other = chat("reset my password");
    const s = reducer(other, { type: "load", state: saved });
    expect(s).toBe(saved);
    const t = s.turns[lastTurnId(s)!];
    expect(t.answer).toMatch(/pharmacist/);
    expect(t.plans).toHaveLength(2); // graph columns come back
    expect(t.escalations).toHaveLength(1);
  });

  it("refused while a run is going, or for a saved chat with an active turn", () => {
    const busy = chat("hi", "t1", initialState, false);
    expect(reducer(busy, { type: "load", state: chat("x") })).toBe(busy);
    const done = chat("x");
    expect(reducer(done, { type: "load", state: busy })).toBe(done);
  });

  it("a restored chat keeps working: next send appends", () => {
    const s = reducer(initialState, { type: "load", state: chat("first") });
    expect(chat("second", "t2", s).order).toEqual(["t1", "t2"]);
  });
});
