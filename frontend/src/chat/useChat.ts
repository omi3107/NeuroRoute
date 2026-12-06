// React glue: owns the reducer and runs one stream per turn.

import { useCallback, useEffect, useReducer, useRef } from "react";
import { authHeaders } from "../api/demoKeys";
import { apiUrl, mockEnabled } from "../lib/config";
import { mockFetch } from "./mock";
import { initialState, isBusy, reducer, type ChatState, type Turn } from "./reducer";
import { HttpError, streamInfer } from "./sse";
import { budgetBody, type Budget } from "./settings";
import { attachBody, displayQuestion, type Attachment } from "./attach";

let seq = 0;
const newId = () => `t${Date.now().toString(36)}${(seq++).toString(36)}`;

/** Turn a thrown fetch/stream error into the user-facing message. */
export function failMessage(e: unknown): { message: string; retryable: boolean } {
  if (e instanceof HttpError) return { message: e.message, retryable: e.status !== 401 && e.status !== 403 };
  if (e instanceof TypeError) {
    // fetch() network failure: backend down, asleep past the proxy timeout, or CORS.
    return { message: "Can't reach the server. It may be waking up — retry in a moment.", retryable: true };
  }
  return { message: e instanceof Error ? e.message : String(e), retryable: true };
}

/** POST body for one run: app id, text and (Custom mode only) the budget. */
export function requestBody(appId: string, question: string, budget?: Budget, attachment?: Attachment) {
  const b = budget ? budgetBody(budget) : undefined;
  const text = question.trim();
  return { app_id: appId, ...(text ? { text } : {}), ...attachBody(attachment), ...(b ? { budget: b } : {}) };
}

type RunOpts = { budget?: Budget; attachment?: Attachment; text: string };

/**
 * What a retry sends. In-memory opts (same page) win. After a reload only the
 * saved request is left: fine for text, but a file turn can't be resent (its bytes
 * were never saved), so null. Very old saved turns have no request: their question
 * is the text, unless it shows an attachment ("📎").
 */
export function retryOpts(t: Turn, mem: RunOpts | undefined): RunOpts | null {
  if (mem) return mem;
  if (t.request) return t.request.hasFile ? null : { text: t.request.text, budget: t.request.budget };
  return t.question.includes("📎") ? null : { text: t.question };
}

export function useChat() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const stateRef = useRef<ChatState>(state);
  stateRef.current = state;
  const aborts = useRef(new Map<string, AbortController>());
  const opts = useRef(new Map<string, RunOpts>()); // retry reuses the turn's text, budget and file

  useEffect(() => {
    const map = aborts.current;
    return () => map.forEach((c) => c.abort()); // stop paying for runs on unmount
  }, []);

  const run = useCallback(async (id: string, appId: string, o: RunOpts) => {
    const ctrl = new AbortController();
    aborts.current.set(id, ctrl);
    try {
      await streamInfer({
        url: `${apiUrl()}/v1/infer/stream`,
        headers: authHeaders(appId),
        body: requestBody(appId, o.text, o.budget, o.attachment),
        onEvent: (event, data) => dispatch({ type: "event", id, event, data }),
        onWaking: () => dispatch({ type: "waking", id }),
        signal: ctrl.signal,
        fetchImpl: mockEnabled() ? mockFetch() : undefined,
      });
      dispatch({ type: "stream_end", id }); // no-op if final/error already arrived
    } catch (e) {
      if (ctrl.signal.aborted) dispatch({ type: "fail", id, message: "Stopped.", retryable: true });
      else dispatch({ type: "fail", id, ...failMessage(e) });
    } finally {
      aborts.current.delete(id);
    }
  }, []);

  const send = useCallback(
    (appId: string, text: string, budget?: Budget, attachment?: Attachment) => {
      const question = displayQuestion(text, attachment);
      if (isBusy(stateRef.current) || !question) return false; // double submit guard
      const id = newId();
      const request = { text, budget, hasFile: !!attachment };
      dispatch({ type: "submit", id, appId, question, request });
      stateRef.current = reducer(stateRef.current, { type: "submit", id, appId, question, request });
      const o = { budget, attachment, text };
      opts.current.set(id, o);
      void run(id, appId, o);
      return true;
    },
    [run],
  );

  const retry = useCallback(
    (id: string) => {
      const t = stateRef.current.turns[id];
      if (!t || t.status !== "error" || isBusy(stateRef.current)) return;
      const o = retryOpts(t, opts.current.get(id));
      if (!o) return; // the file is gone (chat restored after a reload): the user must attach it again
      dispatch({ type: "retry", id });
      stateRef.current = reducer(stateRef.current, { type: "retry", id });
      void run(id, t.appId, o);
    },
    [run],
  );
  const canRetry = useCallback((t: Turn) => !!retryOpts(t, opts.current.get(t.id)), []);

  const stop = useCallback(() => aborts.current.forEach((c) => c.abort()), []);
  const clear = useCallback(() => {
    dispatch({ type: "clear" });
  }, []);

  /** Swap in a saved chat (history). False if a run is going. */
  const load = useCallback((saved: ChatState) => {
    if (isBusy(stateRef.current) || isBusy(saved)) return false;
    dispatch({ type: "load", state: saved });
    stateRef.current = saved;
    return true;
  }, []);

  return { state, busy: isBusy(state), send, retry, canRetry, stop, clear, load };
}
