// In-memory chat history for this browser tab (T-08.08). Pure, tested. No server-side history.

import { isBusy, type ChatState } from "./reducer";

export type SavedChat = { id: string; title: string; appId: string; state: ChatState; updatedAt: number };
export type History = SavedChat[]; // newest first

export const MAX_CHATS = 20; // per app
const TITLE_LEN = 48;

/** Title = first question, one line, cut to fit. */
export function titleOf(state: ChatState): string {
  const first = state.order[0] && state.turns[state.order[0]]?.question;
  const line = (first ?? "").replace(/\s+/g, " ").trim();
  if (!line) return "New chat";
  return line.length > TITLE_LEN ? `${line.slice(0, TITLE_LEN - 1)}…` : line;
}

/**
 * Save (or update) the chat `id`. Empty chats are not saved. A chat that is still
 * streaming is not saved either (its turns would be restored half-done); the caller
 * saves again when the run ends. Each app keeps its newest MAX_CHATS; older ones drop off.
 */
export function upsert(h: History, id: string, appId: string, state: ChatState, now = Date.now()): History {
  if (state.order.length === 0 || isBusy(state)) return h;
  const old = h.find((c) => c.id === id);
  if (old && old.state === state && old.appId === appId) return h; // nothing changed
  const entry: SavedChat = { id, title: titleOf(state), appId, state, updatedAt: old && old.state === state ? old.updatedAt : now };
  const next = [entry, ...h.filter((c) => c.id !== id)];
  let n = 0;
  return next.filter((c) => c.appId !== appId || ++n <= MAX_CHATS);
}

/** One app's chats, newest first (history is kept separate per app). */
export function forApp(h: History, appId: string): History {
  return h.filter((c) => c.appId === appId);
}

/** Case-insensitive match on the title or any question in the chat. */
export function search(h: History, query: string): History {
  const q = query.trim().toLowerCase();
  if (!q) return h;
  return h.filter((c) => c.title.toLowerCase().includes(q) || c.state.order.some((id) => c.state.turns[id]?.question.toLowerCase().includes(q)));
}

/** "just now", "5 min ago", "3 h ago", "2 d ago". */
export function ago(ts: number, now = Date.now()): string {
  const s = Math.max(0, Math.round((now - ts) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export function remove(h: History, id: string): History {
  return h.filter((c) => c.id !== id);
}

/** Last turn of a chat (whose graph + metrics the right panel shows). */
export function lastTurnId(state: ChatState): string | undefined {
  return state.order[state.order.length - 1];
}

// ---- Persistence (browser localStorage) ----

export const HISTORY_KEY = "nr.history.v1";
type Store = Pick<Storage, "getItem" | "setItem">;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

const ARRAYS = ["plans", "running", "steps", "confidences", "escalations", "sources", "unknownEvents"] as const;

/**
 * Make a saved turn safe for the views: every list the UI reads becomes an array
 * (older saves or edited storage may miss one), a non-string answer is dropped.
 * Returns null when the turn can't be used at all.
 */
function repairTurn(t: unknown): Record<string, unknown> | null {
  if (!isObj(t) || typeof t.question !== "string" || typeof t.id !== "string" || typeof t.appId !== "string") return null;
  if (t.status !== "done" && t.status !== "error") return null;
  const out: Record<string, unknown> = { ...t, eventCount: typeof t.eventCount === "number" ? t.eventCount : 0 };
  for (const k of ARRAYS) out[k] = Array.isArray(t[k]) ? t[k] : [];
  out.running = []; // a finished turn runs nothing
  if (t.answer !== undefined && typeof t.answer !== "string") delete out.answer;
  if (t.confidence !== undefined && typeof t.confidence !== "number") delete out.confidence;
  if (t.error !== undefined && !(isObj(t.error) && typeof t.error.message === "string")) out.error = { message: "Failed", retryable: false };
  if (t.final !== undefined && !isObj(t.final)) delete out.final;
  return out;
}

/** Repaired copy of a saved chat, or null if it can't be trusted. */
function repairChat(v: unknown): SavedChat | null {
  if (!validChat(v)) return null;
  const turns: Record<string, unknown> = {};
  for (const id of v.state.order) {
    const t = repairTurn(v.state.turns[id]);
    if (!t) return null;
    turns[id] = t;
  }
  return { ...v, state: { order: [...v.state.order], turns: turns as ChatState["turns"] } };
}

/** A saved chat is trusted only if its shape is right and every turn in `order` exists and is finished. */
function validChat(v: unknown): v is SavedChat {
  if (!isObj(v) || typeof v.id !== "string" || typeof v.title !== "string" || typeof v.appId !== "string" || typeof v.updatedAt !== "number") return false;
  const s = v.state;
  if (!isObj(s) || !isObj(s.turns) || !Array.isArray(s.order) || s.order.length === 0) return false;
  const turns = s.turns;
  return s.order.every((id) => {
    const t = typeof id === "string" ? turns[id] : undefined;
    return isObj(t) && typeof t.question === "string" && Array.isArray(t.steps) && (t.status === "done" || t.status === "error");
  }) && !isBusy(s as ChatState);
}

/** Saved history; bad or missing data gives an empty list (never throws). */
export function loadHistory(store: Store | undefined): History {
  try {
    const raw = store?.getItem(HISTORY_KEY);
    if (!raw) return [];
    const v: unknown = JSON.parse(raw);
    if (!Array.isArray(v)) return [];
    return v.map(repairChat).filter((c): c is SavedChat => c !== null);
  } catch {
    return [];
  }
}

/** Save; if storage is full, drop the oldest chats until it fits. Returns how many were kept. */
export function saveHistory(store: Store | undefined, h: History): number {
  if (!store) return 0;
  for (let list = h; ; list = list.slice(0, Math.floor(list.length / 2))) {
    try {
      store.setItem(HISTORY_KEY, JSON.stringify(list));
      return list.length;
    } catch {
      if (list.length === 0) return 0; // storage blocked
    }
  }
}
