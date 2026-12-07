// Edge cases from the SPEC-08 code review (live check 6 Dec): markdown, (n) citations,
// stalled streams, 413 wording, retry after reload, damaged saved history.
import { describe, expect, it, vi } from "vitest";
import { splitCitations } from "./citations";
import { HISTORY_KEY, loadHistory } from "./history";
import { inline, parseMarkdown, plainMath } from "./markdown";
import { initialState, reducer, type Turn } from "./reducer";
import { httpMessage, StallError, streamInfer } from "./sse";
import type { Source } from "./types";
import { retryOpts } from "./useChat";

describe("markdown subset", () => {
  it("bold, italic, code and safe links; unsafe links stay text", () => {
    expect(inline("go **Forgot password** _now_ `x` [docs](https://a.b) [bad](javascript:alert(1))")).toEqual([
      { t: "text", v: "go " },
      { t: "b", v: "Forgot password" },
      { t: "text", v: " " },
      { t: "i", v: "now" },
      { t: "text", v: " " },
      { t: "code", v: "x" },
      { t: "text", v: " " },
      { t: "link", v: "docs", href: "https://a.b/" },
      { t: "text", v: " [bad](javascript:alert(1))" },
    ]);
  });
  it("no false italics inside words or math, [n] citations untouched", () => {
    expect(inline("snake_case_name and 2*3*4 [1]")).toEqual([{ t: "text", v: "snake_case_name and 2*3*4 [1]" }]);
  });
  it("blocks: heading, paragraphs, bullet and numbered lists (blank lines inside a list keep one list)", () => {
    const b = parseMarkdown("## Steps\nIntro line\n\n- one\n\n- two\n1. a\n2) b\n\nEnd");
    expect(b.map((x) => x.t)).toEqual(["h", "p", "ul", "ol", "p"]);
    expect(b[2]).toMatchObject({ t: "ul", items: [[{ v: "one" }], [{ v: "two" }]] });
    expect(b[3]).toMatchObject({ t: "ol", start: 1, items: [[{ v: "a" }], [{ v: "b" }]] });
  });
  it("empty / whitespace answer gives no blocks; CRLF handled; a lone '*' is text", () => {
    expect(parseMarkdown("")).toEqual([]);
    expect(parseMarkdown(" \n\n ")).toEqual([]);
    expect(parseMarkdown("a\r\nb")).toEqual([{ t: "p", inl: [{ t: "text", v: "a\nb" }] }]);
    expect(inline("5 * 3")).toEqual([{ t: "text", v: "5 * 3" }]);
  });
  it("very long answer parses quickly", () => {
    const long = Array.from({ length: 5000 }, (_, i) => `- item **${i}** [1]`).join("\n");
    const t0 = performance.now();
    const b = parseMarkdown(long);
    expect(b).toHaveLength(1);
    expect(performance.now() - t0).toBeLessThan(1000);
  });
});

describe("citations: (n) style", () => {
  const S: Source[] = [{ n: 1, kind: "doc", title: "A" }];
  it("(1) links when source 1 exists; (2) and (2024) stay text", () => {
    const parts = splitCitations("within 14 days (1). Step (2) in (2024).", S);
    expect(parts.map((p) => ("n" in p ? p.n : p.text))).toEqual(["within 14 days ", 1, ". Step (2) in (2024)."]);
  });
});

describe("413 wording", () => {
  it("says Too large and keeps the backend reason", () => {
    expect(httpMessage(413, "audio is 90 s (max 60 s)")).toBe("Too large: audio is 90 s (max 60 s).");
  });
});

describe("stalled stream", () => {
  const silentAfter = (first: string): typeof fetch =>
    (async (_u: unknown, init?: RequestInit) => {
      const body = new ReadableStream<Uint8Array>({
        start(c) {
          c.enqueue(new TextEncoder().encode(first));
          init?.signal?.addEventListener("abort", () => c.error(new DOMException("aborted", "AbortError")));
        },
      });
      return new Response(body, { status: 200 });
    }) as typeof fetch;

  it("aborts with StallError when nothing arrives for idleMs, after delivering earlier events", async () => {
    vi.useFakeTimers();
    const got: string[] = [];
    const p = streamInfer({
      url: "x",
      headers: {},
      body: {},
      idleMs: 1000,
      onEvent: (e) => got.push(e),
      fetchImpl: silentAfter('event: plan\ndata: {"nodes":[]}\n\n'),
    });
    const caught = p.catch((e) => e);
    await vi.advanceTimersByTimeAsync(1500);
    const err = await caught;
    vi.useRealTimers();
    expect(err).toBeInstanceOf(StallError);
    expect(String(err.message)).toMatch(/stalled/);
    expect(got).toEqual(["plan"]);
  });

  it("pings keep the stream alive (no stall while comments arrive)", async () => {
    vi.useFakeTimers();
    let ctl!: ReadableStreamDefaultController<Uint8Array>;
    const fetchImpl = (async () =>
      new Response(new ReadableStream<Uint8Array>({ start: (c) => void (ctl = c) }), { status: 200 })) as unknown as typeof fetch;
    const p = streamInfer({ url: "x", headers: {}, body: {}, idleMs: 1000, onEvent: () => {}, fetchImpl });
    for (let i = 0; i < 5; i++) {
      await vi.advanceTimersByTimeAsync(800);
      ctl.enqueue(new TextEncoder().encode(": ping\n\n"));
    }
    ctl.close();
    await expect(p).resolves.toBe("ended");
    vi.useRealTimers();
  });

  it("user Stop still aborts normally (not reported as a stall)", async () => {
    const ctrl = new AbortController();
    const p = streamInfer({ url: "x", headers: {}, body: {}, idleMs: 60_000, signal: ctrl.signal, onEvent: () => {}, fetchImpl: silentAfter(": ping\n\n") });
    setTimeout(() => ctrl.abort(), 10);
    const err = await p.catch((e) => e);
    expect(err).not.toBeInstanceOf(StallError);
  });
});

describe("retry after a reload (no in-memory request)", () => {
  const base = (over: Partial<Turn>): Turn =>
    reducer(initialState, { type: "submit", id: "t", appId: "a", question: "q" }).turns.t && { ...reducer(initialState, { type: "submit", id: "t", appId: "a", question: "q" }).turns.t, ...over };

  it("text turn: resends the saved text and budget", () => {
    const t = base({ question: "hello", request: { text: "hello", budget: { mode: "custom", maxCostUsd: 0.01, maxMs: 5000 }, hasFile: false } });
    expect(retryOpts(t, undefined)).toEqual({ text: "hello", budget: { mode: "custom", maxCostUsd: 0.01, maxMs: 5000 } });
  });
  it("file turn: can't be resent (bytes not saved) -> null, never the 📎 label as text", () => {
    expect(retryOpts(base({ question: "📎 sign.png", request: { text: "", hasFile: true } }), undefined)).toBeNull();
    expect(retryOpts(base({ question: "what is this?\n📎 a.png" }), undefined)).toBeNull(); // old save without request
  });
  it("same page: in-memory opts (with the file) win", () => {
    const mem = { text: "", attachment: { kind: "image" as const, name: "a.png", size: 1, dataUrl: "data:," } };
    expect(retryOpts(base({ request: { text: "", hasFile: true } }), mem)).toBe(mem);
  });
  it("submit keeps the request on the turn and a retry keeps it too", () => {
    let s = reducer(initialState, { type: "submit", id: "t", appId: "a", question: "q", request: { text: "q", hasFile: false } });
    s = reducer(s, { type: "fail", id: "t", message: "x" });
    s = reducer(s, { type: "retry", id: "t" });
    expect(s.turns.t.request).toEqual({ text: "q", hasFile: false });
  });
});

describe("saved history is repaired on load (old or damaged data never crashes the views)", () => {
  const store = (v: unknown) => ({ getItem: () => JSON.stringify(v), setItem: () => {} });
  const chat = (turn: Record<string, unknown>) => ({
    id: "c1",
    title: "q",
    appId: "a",
    updatedAt: 1,
    state: { order: ["t"], turns: { t: { id: "t", appId: "a", question: "q", status: "done", steps: [], ...turn } } },
  });

  it("missing lists become empty arrays, running is cleared", () => {
    const [c] = loadHistory(store([chat({ running: ["0:x"] })]));
    const t = c.state.turns.t;
    for (const k of ["plans", "steps", "confidences", "escalations", "sources", "unknownEvents", "running"] as const) expect(t[k]).toEqual([]);
  });
  it("wrong-typed fields are dropped or replaced", () => {
    const [c] = loadHistory(store([chat({ answer: 42, confidence: "high", final: "x", status: "error", error: "boom" })]));
    const t = c.state.turns.t;
    expect(t.answer).toBeUndefined();
    expect(t.confidence).toBeUndefined();
    expect(t.final).toBeUndefined();
    expect(t.error).toEqual({ message: "Failed", retryable: false });
  });
  it("a turn without id/appId, or still streaming, drops the whole chat", () => {
    expect(loadHistory(store([chat({ id: 5 })]))).toEqual([]);
    expect(loadHistory(store([chat({ status: "streaming" })]))).toEqual([]);
    expect(HISTORY_KEY).toBe("nr.history.v1");
  });
});

describe("plainMath (LaTeX in answers -> readable text)", () => {
  it("turns display maths and spacing commands into plain text", () => {
    // the live answer from 7 Dec (screenshot in T-09.05)
    const src = String.raw`Using the calculator:

\[
31 \;-\; 6 \;-\; 23 \;=\; 2
\]

So **2 years**.`;
    expect(plainMath(src)).toBe("Using the calculator:\n\n31 − 6 − 23 = 2\n\nSo **2 years**.");
  });
  it("handles inline maths, fractions, times and text", () => {
    expect(plainMath(String.raw`Each costs \(\frac{3}{4} \times 8 = 6\) \text{dollars}`)).toBe(
      "Each costs 3/4 × 8 = 6 dollars",
    );
  });
  it("leaves normal text, paths and dates alone", () => {
    for (const s of [String.raw`Open C:\Users\me on 2026-12-07`, "10 - 3 = 7", "plain answer"]) {
      expect(plainMath(s)).toBe(s);
    }
  });
});

describe("live 7 Dec: gpt-oss citations and repeated doc sections", () => {
  it("【1】 links like [1]", () => {
    const parts = splitCitations("first【1】.", [{ n: 1, kind: "doc", title: "A" }]);
    expect(parts.map((p) => ("n" in p ? p.n : p.text))).toEqual(["first", 1, "."]);
  });
});

describe("indented bullets (live 7 Dec)", () => {
  it("'    *   x' is a list item, not text", () => {
    expect(parseMarkdown("1. Step\n\n    *   Age = 31 + 6 = 37").map((b) => b.t)).toEqual(["ol", "ul"]);
  });
});
