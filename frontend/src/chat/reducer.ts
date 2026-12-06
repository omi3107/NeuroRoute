// One pure reducer: (state, action) -> state. Every SSE event of every request
// goes through here, so chat, graph and metrics views are just reads of this state
// (SPEC-08 user story 17). No React, no fetch: testable with plain event lists.

import type { Budget } from "./settings";
import type {
  AppUsed,
  Confidence,
  ErrorPayload,
  Escalation,
  FinalResponse,
  NodeStart,
  Normalized,
  Plan,
  Profile,
  Source,
  Step,
} from "./types";

export type TurnStatus =
  | "connecting" // request sent, no event yet
  | "waking" // no event for a while: the free backend is probably cold-starting
  | "streaming" // events arriving
  | "done" // got `final`
  | "error"; // got `error`, an HTTP error, or the stream dropped

export type TurnError = { message: string; retryable: boolean; requestId?: string };

/** What was sent (kept with the turn and in saved history; the file bytes are not kept). */
export type SentRequest = { text: string; budget?: Budget; hasFile: boolean };

export type Turn = {
  id: string; // client id (the server's request_id only arrives with `final`/`error`)
  appId: string;
  question: string;
  request?: SentRequest;
  status: TurnStatus;
  app?: AppUsed;
  normalized?: Normalized;
  profile?: Profile;
  plans: Plan[];
  running: string[]; // "<plan_index>:<node_id>" keys of nodes started, not ended
  steps: Step[];
  confidences: Confidence[];
  escalations: Escalation[];
  cache?: unknown;
  answer?: string;
  confidence?: number;
  lowConfidence?: boolean;
  sources: Source[];
  final?: FinalResponse;
  error?: TurnError;
  unknownEvents: string[]; // event names we don't know (newer backend): kept, not fatal
  eventCount: number;
};

export type ChatState = { turns: Record<string, Turn>; order: string[] };

export type Action =
  | { type: "submit"; id: string; appId: string; question: string; request?: SentRequest }
  | { type: "retry"; id: string }
  | { type: "waking"; id: string }
  | { type: "event"; id: string; event: string; data: unknown }
  | { type: "fail"; id: string; message: string; retryable?: boolean }
  | { type: "stream_end"; id: string }
  | { type: "clear" }
  | { type: "load"; state: ChatState };

export const initialState: ChatState = { turns: {}, order: [] };

const ACTIVE: TurnStatus[] = ["connecting", "waking", "streaming"];
export const isActive = (t: Turn) => ACTIVE.includes(t.status);

/** True while any request is in flight: the UI blocks a second send (double submit). */
export function isBusy(state: ChatState): boolean {
  return state.order.some((id) => isActive(state.turns[id]));
}

export const nodeKey = (planIndex: number, nodeId: string) => `${planIndex}:${nodeId}`;

function newTurn(id: string, appId: string, question: string, request?: SentRequest): Turn {
  return {
    id,
    appId,
    question,
    ...(request ? { request } : {}),
    status: "connecting",
    plans: [],
    running: [],
    steps: [],
    confidences: [],
    escalations: [],
    sources: [],
    unknownEvents: [],
    eventCount: 0,
  };
}

/** Backend `detail` can be a string, a list of model errors, or FastAPI's 422 list. */
export function detailText(detail: unknown): string {
  if (typeof detail === "string") return detail || "unknown error";
  if (Array.isArray(detail)) {
    const parts = detail.map((d) =>
      typeof d === "string" ? d : d && typeof d === "object" && "msg" in d ? String(d.msg) : JSON.stringify(d),
    );
    return parts.join("; ") || "unknown error";
  }
  if (detail == null) return "unknown error";
  return JSON.stringify(detail);
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null;

function applyEvent(t: Turn, event: string, data: unknown): Turn {
  const base = { ...t, status: "streaming" as TurnStatus, eventCount: t.eventCount + 1 };
  if (!isObj(data)) {
    // A known event with a broken payload is skipped, not fatal.
    return { ...base, unknownEvents: [...t.unknownEvents, event] };
  }
  switch (event) {
    case "app":
      return { ...base, app: data as AppUsed };
    case "normalized":
      return { ...base, normalized: data as Normalized };
    case "cache":
      return { ...base, cache: data };
    case "profile":
      return { ...base, profile: data as Profile };
    case "plan":
      return { ...base, plans: [...t.plans, data as Plan] };
    case "node_start": {
      const n = data as NodeStart;
      const key = nodeKey(n.plan_index ?? 0, n.id);
      return t.running.includes(key) ? base : { ...base, running: [...t.running, key] };
    }
    case "node_end": {
      const s = data as Step;
      const key = nodeKey(s.plan_index ?? 0, s.node_id);
      return { ...base, steps: [...t.steps, s], running: t.running.filter((k) => k !== key) };
    }
    case "confidence":
      return { ...base, confidences: [...t.confidences, data as Confidence] };
    case "escalate":
      return { ...base, escalations: [...t.escalations, data as Escalation] };
    case "final": {
      const f = data as FinalResponse;
      return {
        ...base,
        status: "done",
        running: [],
        final: f,
        answer: typeof f.answer === "string" ? f.answer : "",
        confidence: f.confidence,
        lowConfidence: f.low_confidence,
        sources: Array.isArray(f.sources) ? f.sources : [],
      };
    }
    case "error": {
      const e = data as ErrorPayload;
      return {
        ...base,
        status: "error",
        running: [],
        error: { message: detailText(e.detail), retryable: true, requestId: e.request_id },
      };
    }
    default:
      return { ...base, unknownEvents: [...t.unknownEvents, event] };
  }
}

export function reducer(state: ChatState, action: Action): ChatState {
  if (action.type === "clear") return isBusy(state) ? state : initialState;
  if (action.type === "load") {
    // Restore a saved chat. Refused while a run is going (it would orphan the stream);
    // a saved chat that somehow holds an active turn is refused too.
    return isBusy(state) || isBusy(action.state) ? state : action.state;
  }
  if (action.type === "submit") {
    const question = action.question.trim();
    if (!question || isBusy(state) || state.turns[action.id]) return state; // double submit / empty
    return {
      turns: { ...state.turns, [action.id]: newTurn(action.id, action.appId, question, action.request) },
      order: [...state.order, action.id],
    };
  }

  const t = state.turns[action.id];
  if (!t) return state; // event for a turn we don't know (e.g. after clear): ignore
  const put = (next: Turn): ChatState =>
    next === t ? state : { ...state, turns: { ...state.turns, [t.id]: next } };

  switch (action.type) {
    case "retry":
      // Only a failed turn can be retried, and only when nothing else is running.
      if (t.status !== "error" || isBusy(state)) return state;
      return put(newTurn(t.id, t.appId, t.question, t.request));
    case "waking":
      return put(t.status === "connecting" ? { ...t, status: "waking" } : t);
    case "event":
      // Late events after the end (final/error/drop) are ignored.
      return put(isActive(t) ? applyEvent(t, action.event, action.data) : t);
    case "fail":
      return put(
        isActive(t)
          ? {
              ...t,
              status: "error",
              running: [],
              error: { message: action.message, retryable: action.retryable ?? true },
            }
          : t,
      );
    case "stream_end":
      // Stream closed without `final` or `error`: the connection dropped mid-way.
      // The POST stream can't be resumed (the backend cancels the run), so offer a retry.
      return put(
        isActive(t)
          ? {
              ...t,
              status: "error",
              running: [],
              error: { message: "Connection lost before the answer arrived.", retryable: true },
            }
          : t,
      );
  }
}
