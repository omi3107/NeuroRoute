import { afterEach, describe, expect, it, vi } from "vitest";
import { frame, mockFetch } from "./mock";
import { HttpError, SseParser, httpMessage, streamInfer } from "./sse";

/** fetch look-alike returning the given chunks as the body (optionally erroring after). */
function chunkFetch(chunks: string[], opts: { status?: number; errorAfter?: boolean; delayMs?: number } = {}) {
  return vi.fn(async () => {
    const enc = new TextEncoder();
    let i = 0;
    const body = new ReadableStream<Uint8Array>({
      async pull(c) {
        if (i === 0 && opts.delayMs) await new Promise((r) => setTimeout(r, opts.delayMs));
        if (i < chunks.length) c.enqueue(enc.encode(chunks[i++]));
        else if (opts.errorAfter) c.error(new TypeError("network error"));
        else c.close();
      },
    });
    return new Response(opts.status && opts.status >= 400 ? chunks.join("") : body, { status: opts.status ?? 200 });
  }) as unknown as typeof fetch;
}

const collect = () => {
  const got: [string, unknown][] = [];
  return { got, onEvent: (e: string, d: unknown) => got.push([e, d]) };
};

afterEach(() => vi.useRealTimers());

describe("SseParser", () => {
  it("parses events split at any byte, ignores ping comments, handles CRLF", () => {
    const text = `: ping\n\n${frame("plan", { a: 1 }, 1)}`.replace(/\n/g, "\r\n") + frame("final", { b: "é" }, 2);
    const p = new SseParser();
    const out = [...text].flatMap((ch) => p.push(ch));
    expect(out).toEqual([
      { event: "plan", data: '{"a":1}', id: "1" },
      { event: "final", data: '{"b":"é"}', id: "2" },
    ]);
  });

  it("joins multi-line data and defaults the event name to 'message'", () => {
    expect(new SseParser().push("data: a\ndata: b\n\n")).toEqual([{ event: "message", data: "a\nb", id: undefined }]);
  });

  it("blank line with no data dispatches nothing", () => {
    expect(new SseParser().push("event: x\n\n\n")).toEqual([]);
  });
});

describe("streamInfer", () => {
  const base = { url: "http://x/v1/infer/stream", headers: {}, body: { text: "hi" } };

  it("delivers parsed JSON events across chunk boundaries", async () => {
    const s = frame("app", { id: 1 }, 1) + frame("final", { answer: "ok" }, 2);
    const { got, onEvent } = collect();
    await streamInfer({ ...base, onEvent, fetchImpl: chunkFetch([s.slice(0, 7), s.slice(7, 40), s.slice(40)]) });
    expect(got).toEqual([["app", { id: 1 }], ["final", { answer: "ok" }]]);
  });

  it("bad JSON data -> undefined payload, stream continues", async () => {
    const { got, onEvent } = collect();
    await streamInfer({ ...base, onEvent, fetchImpl: chunkFetch(["event: plan\ndata: {oops\n\n", frame("final", {}, 2)]) });
    expect(got).toEqual([["plan", undefined], ["final", {}]]);
  });

  it("flushes a last event that is missing its blank line", async () => {
    const { got, onEvent } = collect();
    await streamInfer({ ...base, onEvent, fetchImpl: chunkFetch(['event: final\ndata: {"x":1}']) });
    expect(got).toEqual([["final", { x: 1 }]]);
  });

  it("non-2xx: HttpError with the backend's detail", async () => {
    const f = chunkFetch([JSON.stringify({ detail: "bad key" })], { status: 401 });
    await expect(streamInfer({ ...base, onEvent: () => {}, fetchImpl: f })).rejects.toMatchObject({
      status: 401,
      message: expect.stringContaining("bad key"),
    });
  });

  it("non-JSON error page (proxy HTML) still gives a message", async () => {
    const f = chunkFetch(["<html>Bad Gateway</html>"], { status: 502 });
    const e = await streamInfer({ ...base, onEvent: () => {}, fetchImpl: f }).catch((x) => x);
    expect(e).toBeInstanceOf(HttpError);
    expect(e.message).toMatch(/^Server error \(502\)/);
  });

  it("mid-stream network drop rejects after delivering earlier events", async () => {
    const { got, onEvent } = collect();
    const p = streamInfer({ ...base, onEvent, fetchImpl: chunkFetch([frame("app", {}, 1)], { errorAfter: true }) });
    await expect(p).rejects.toThrow("network error");
    expect(got).toEqual([["app", {}]]);
  });

  it("slow first byte calls onWaking once; fast stream never does", async () => {
    const onWaking = vi.fn();
    await streamInfer({ ...base, onEvent: () => {}, onWaking, wakeAfterMs: 20, fetchImpl: chunkFetch([frame("final", {}, 1)], { delayMs: 60 }) });
    expect(onWaking).toHaveBeenCalledTimes(1);
    const fast = vi.fn();
    await streamInfer({ ...base, onEvent: () => {}, onWaking: fast, wakeAfterMs: 50, fetchImpl: chunkFetch([frame("final", {}, 1)]) });
    await new Promise((r) => setTimeout(r, 80));
    expect(fast).not.toHaveBeenCalled(); // timer cleared at the end
  });

  it("sends POST with SSE Accept header and JSON body", async () => {
    const f = chunkFetch([]);
    await streamInfer({ ...base, headers: { Authorization: "Bearer k" }, onEvent: () => {}, fetchImpl: f });
    const [, init] = (f as unknown as ReturnType<typeof vi.fn>).mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(init.headers).toMatchObject({ Authorization: "Bearer k", Accept: "text/event-stream" });
    expect(init.body).toBe('{"text":"hi"}');
  });

  it("works end to end with the mock backend (escalation scenario)", async () => {
    const { got, onEvent } = collect();
    await streamInfer({ ...base, body: { text: "escalate please" }, onEvent, fetchImpl: mockFetch(0, 0) });
    const names = got.map((g) => g[0]);
    expect(names[0]).toBe("app");
    expect(names).toContain("escalate");
    expect(names[names.length - 1]).toBe("final");
  });

  it("abort mid-stream rejects", async () => {
    const ctrl = new AbortController();
    const p = streamInfer({ ...base, body: { text: "hi" }, onEvent: () => ctrl.abort(), signal: ctrl.signal, fetchImpl: mockFetch(5, 0) });
    await expect(p).rejects.toBeTruthy();
  });
});

describe("httpMessage", () => {
  it("maps statuses to friendly text", () => {
    expect(httpMessage(429, null)).toMatch(/Too many requests/);
    expect(httpMessage(403, "wrong app")).toMatch(/demo key/);
    expect(httpMessage(413, null)).toMatch(/^Too large/);
    expect(httpMessage(503, "down")).toBe("Server error (503): down.");
  });
});
