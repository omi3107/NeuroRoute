import { describe, expect, it } from "vitest";
import { ago, forApp, HISTORY_KEY, lastTurnId, loadHistory, MAX_CHATS, remove, saveHistory, search, titleOf, upsert, type History } from "./history";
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

describe("per-app history", () => {
  it("keeps apps apart and caps each app on its own", () => {
    let h: History = upsert([], "s1", "support_bot", chat("billing"), 1);
    for (let i = 0; i < MAX_CHATS + 2; i++) h = upsert(h, `a${i}`, "ar_assistant", chat(`q${i}`), i + 2);
    expect(forApp(h, "ar_assistant")).toHaveLength(MAX_CHATS);
    expect(forApp(h, "support_bot").map((c) => c.id)).toEqual(["s1"]);
    expect(forApp(h, "venturexr_tutor")).toEqual([]);
  });

  it("search matches title or any question, ignores case", () => {
    const a = chat("Reset my password");
    const b = chat("later question", "t2", chat("refund policy"));
    const h = upsert(upsert([], "a", "x", a, 1), "b", "x", b, 2);
    expect(search(h, "  ").map((c) => c.id)).toEqual(["b", "a"]);
    expect(search(h, "PASSWORD").map((c) => c.id)).toEqual(["a"]);
    expect(search(h, "later").map((c) => c.id)).toEqual(["b"]);
    expect(search(h, "nope")).toEqual([]);
  });

  it("ago reads short relative times", () => {
    const now = 1_000_000_000;
    expect(ago(now - 5_000, now)).toBe("just now");
    expect(ago(now + 5_000, now)).toBe("just now");
    expect(ago(now - 5 * 60_000, now)).toBe("5 min ago");
    expect(ago(now - 3 * 3_600_000, now)).toBe("3 h ago");
    expect(ago(now - 2 * 86_400_000, now)).toBe("2 d ago");
  });
});

describe("history storage", () => {
  const mem = () => {
    const m = new Map<string, string>();
    return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
  };

  it("round-trips through storage", () => {
    const s = mem();
    const h = upsert(upsert([], "a", "support_bot", chat("one"), 1), "b", "ar_assistant", chat("two"), 2);
    expect(saveHistory(s, h)).toBe(2);
    expect(loadHistory(s)).toEqual(h);
  });

  it("bad or missing data -> empty, bad rows dropped", () => {
    const s = mem();
    expect(loadHistory(s)).toEqual([]);
    expect(loadHistory(undefined)).toEqual([]);
    s.setItem(HISTORY_KEY, "{not json");
    expect(loadHistory(s)).toEqual([]);
    const good = upsert([], "a", "x", chat("ok"), 1)[0];
    const half = { ...good, id: "h", state: chat("x", "t1", initialState, false) };
    s.setItem(HISTORY_KEY, JSON.stringify([good, { id: 1 }, half, { ...good, id: "o", state: { turns: {}, order: ["missing"] } }]));
    expect(loadHistory(s).map((c) => c.id)).toEqual(["a"]);
  });

  it("full storage drops oldest until it fits; blocked storage saves nothing", () => {
    let h: History = [];
    for (let i = 0; i < 8; i++) h = upsert(h, `c${i}`, "x", chat(`q${i}`), i);
    const s = mem();
    const tight = { ...s, setItem: (k: string, v: string) => (v.length > JSON.stringify(h.slice(0, 2)).length ? (() => { throw new Error("quota"); })() : s.setItem(k, v)) };
    expect(saveHistory(tight, h)).toBe(2);
    expect(loadHistory(s).map((c) => c.id)).toEqual(["c7", "c6"]);
    expect(saveHistory({ getItem: () => null, setItem: () => { throw new Error("blocked"); } }, h)).toBe(0);
  });
});
