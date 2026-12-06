// React glue: owns the reducer and runs one stream per turn.

import { useCallback, useEffect, useReducer, useRef } from "react";
import { authHeaders } from "../api/demoKeys";
import { apiUrl, mockEnabled } from "../lib/config";
import { mockFetch } from "./mock";
import { initialState, isBusy, reducer, type ChatState } from "./reducer";
import { HttpError, streamInfer } from "./sse";
import { budgetBody, type Budget } from "./settings";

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
export function requestBody(appId: string, question: string, budget?: Budget) {
  const b = budget ? budgetBody(budget) : undefined;
  return b ? { app_id: appId, text: question, budget: b } : { app_id: appId, text: question };
}

export function useChat() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const stateRef = useRef<ChatState>(state);
  stateRef.current = state;
  const aborts = useRef(new Map<string, AbortController>());
  const budgets = useRef(new Map<string, Budget | undefined>()); // retry reuses the turn's budget

  useEffect(() => {
    const map = aborts.current;
    return () => map.forEach((c) => c.abort()); // stop paying for runs on unmount
  }, []);

  const run = useCallback(async (id: string, appId: string, question: string, budget?: Budget) => {
    const ctrl = new AbortController();
    aborts.current.set(id, ctrl);
    try {
      await streamInfer({
        url: `${apiUrl()}/v1/infer/stream`,
        headers: authHeaders(appId),
        body: requestBody(appId, question, budget),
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
    (appId: string, question: string, budget?: Budget) => {
      if (isBusy(stateRef.current) || !question.trim()) return false; // double submit guard
      const id = newId();
      dispatch({ type: "submit", id, appId, question });
      stateRef.current = reducer(stateRef.current, { type: "submit", id, appId, question });
      budgets.current.set(id, budget);
      void run(id, appId, question.trim(), budget);
      return true;
    },
    [run],
  );

  const retry = useCallback(
    (id: string) => {
      const t = stateRef.current.turns[id];
      if (!t || t.status !== "error" || isBusy(stateRef.current)) return;
      dispatch({ type: "retry", id });
      stateRef.current = reducer(stateRef.current, { type: "retry", id });
      void run(id, t.appId, t.question, budgets.current.get(id));
    },
    [run],
  );

  const stop = useCallback(() => aborts.current.forEach((c) => c.abort()), []);
  const clear = useCallback(() => {
    if (!isBusy(stateRef.current)) budgets.current.clear();
    dispatch({ type: "clear" });
  }, []);

  return { state, busy: isBusy(state), send, retry, stop, clear };
}
