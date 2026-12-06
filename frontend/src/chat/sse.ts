// fetch-based SSE client for POST /v1/infer/stream. The browser's EventSource
// only does GET, so we read the response body ourselves and split it into events.

export type SseEvent = { event: string; data: string; id?: string };

/** Incremental SSE parser: feed it text chunks (cut anywhere), get whole events. */
export class SseParser {
  private buf = "";
  private event = "";
  private data: string[] = [];
  private id: string | undefined;

  push(chunk: string): SseEvent[] {
    this.buf += chunk;
    const out: SseEvent[] = [];
    // A line ends at \n, \r\n or \r. Keep a trailing \r: it may be half of \r\n.
    for (;;) {
      const m = /\r\n|\n|\r(?!$)/.exec(this.buf);
      if (!m) break;
      const line = this.buf.slice(0, m.index);
      this.buf = this.buf.slice(m.index + m[0].length);
      const ev = this.line(line);
      if (ev) out.push(ev);
    }
    return out;
  }

  private line(line: string): SseEvent | null {
    if (line === "") {
      if (this.data.length === 0) {
        this.event = "";
        return null;
      }
      const ev: SseEvent = { event: this.event || "message", data: this.data.join("\n"), id: this.id };
      this.event = "";
      this.data = [];
      return ev;
    }
    if (line.startsWith(":")) return null; // comment, e.g. the backend's ": ping"
    const i = line.indexOf(":");
    const field = i === -1 ? line : line.slice(0, i);
    let value = i === -1 ? "" : line.slice(i + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") this.event = value;
    else if (field === "data") this.data.push(value);
    else if (field === "id") this.id = value;
    return null;
  }
}

export class HttpError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export type StreamOptions = {
  url: string; // full URL of /v1/infer/stream
  headers: Record<string, string>;
  body: unknown;
  onEvent: (event: string, data: unknown) => void;
  /** Called once if nothing arrives within wakeAfterMs (cold start). */
  onWaking?: () => void;
  wakeAfterMs?: number;
  /** Abort when the open stream sends nothing (not even the 15 s `: ping`) for this long. */
  idleMs?: number;
  signal?: AbortSignal;
  fetchImpl?: typeof fetch;
};

/** Friendly text for HTTP errors before the stream starts (4xx/5xx JSON bodies). */
export function httpMessage(status: number, detail: string | null): string {
  const d = detail ? `: ${detail}` : "";
  if (status === 401 || status === 403) return `Not allowed (${status})${d}. Check the demo key for this app.`;
  if (status === 429) return `Too many requests for this app${d}. Wait a minute and retry.`;
  if (status === 413) return `Too large${d}.`; // long text, big file, long audio, many pages
  if (status === 422) return `The request was rejected${d}.`;
  if (status >= 500) return `Server error (${status})${d}.`;
  return `Request failed (${status})${d}.`;
}

/**
 * POST and read the stream. Resolves "ended" when the body closes (the caller's
 * reducer knows whether `final`/`error` arrived). Rejects with HttpError for a
 * non-2xx reply, or the fetch/read error (network drop, abort).
 */
/** The open stream went silent for longer than `idleMs`. */
export class StallError extends Error {}

export async function streamInfer(o: StreamOptions): Promise<"ended"> {
  const doFetch = o.fetchImpl ?? fetch;
  const timer = setTimeout(() => {
    o.onWaking?.();
  }, o.wakeAfterMs ?? 4000);
  // Our own controller: the caller's Stop aborts it, and so does the idle watchdog.
  const inner = new AbortController();
  const onOuterAbort = () => inner.abort();
  if (o.signal?.aborted) inner.abort();
  o.signal?.addEventListener("abort", onOuterAbort);
  const idleMs = o.idleMs ?? 60_000;
  let idle: ReturnType<typeof setTimeout> | undefined;
  let stalled = false;
  const stallError = () => new StallError(`No data from the server for ${Math.round(idleMs / 1000)} s: the connection stalled.`);
  try {
    const r = await doFetch(o.url, {
      method: "POST",
      headers: { ...o.headers, Accept: "text/event-stream" },
      body: JSON.stringify(o.body),
      signal: inner.signal,
    });
    if (!r.ok) {
      clearTimeout(timer);
      const text = await r.text().catch(() => "");
      let detail: string | null = null;
      try {
        const j = JSON.parse(text);
        detail = typeof j.detail === "string" ? j.detail : j.detail ? JSON.stringify(j.detail) : null;
      } catch {
        detail = text.trim().slice(0, 200) || null; // e.g. an HTML error page from a proxy
      }
      throw new HttpError(r.status, httpMessage(r.status, detail));
    }
    if (!r.body) throw new Error("The server sent no stream body.");
    const reader = r.body.getReader();
    // Any bytes (pings included) prove the connection is alive; silence past idleMs aborts.
    const kick = () => {
      clearTimeout(idle);
      idle = setTimeout(() => {
        stalled = true;
        inner.abort();
        void reader.cancel().catch(() => {}); // unblock a pending read()
      }, idleMs);
    };
    kick();
    const decoder = new TextDecoder();
    const parser = new SseParser();
    const handle = (evs: SseEvent[]) => {
      for (const ev of evs) {
        clearTimeout(timer);
        let data: unknown;
        try {
          data = JSON.parse(ev.data);
        } catch {
          data = undefined; // reducer records it as unreadable, stream goes on
        }
        o.onEvent(ev.event, data);
      }
    };
    for (;;) {
      const { done, value } = await reader.read();
      if (stalled) throw stallError();
      if (done) break;
      kick();
      handle(parser.push(decoder.decode(value, { stream: true })));
    }
    handle(parser.push(decoder.decode() + "\n\n")); // flush a last event missing its blank line
    return "ended";
  } catch (e) {
    throw stalled ? stallError() : e;
  } finally {
    clearTimeout(timer);
    clearTimeout(idle);
    o.signal?.removeEventListener("abort", onOuterAbort);
  }
}
