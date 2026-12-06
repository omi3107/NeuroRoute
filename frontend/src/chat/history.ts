// In-memory chat history for this browser tab (T-08.08). Pure, tested. No server-side history.

import { isBusy, type ChatState } from "./reducer";

export type SavedChat = { id: string; title: string; appId: string; state: ChatState; updatedAt: number };
export type History = SavedChat[]; // newest first

export const MAX_CHATS = 20;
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
 * saves again when the run ends. Oldest beyond MAX_CHATS drop off.
 */
export function upsert(h: History, id: string, appId: string, state: ChatState, now = Date.now()): History {
  if (state.order.length === 0 || isBusy(state)) return h;
  const old = h.find((c) => c.id === id);
  if (old && old.state === state && old.appId === appId) return h; // nothing changed
  const entry: SavedChat = { id, title: titleOf(state), appId, state, updatedAt: old && old.state === state ? old.updatedAt : now };
  return [entry, ...h.filter((c) => c.id !== id)].slice(0, MAX_CHATS);
}

export function remove(h: History, id: string): History {
  return h.filter((c) => c.id !== id);
}

/** Last turn of a chat (whose graph + metrics the right panel shows). */
export function lastTurnId(state: ChatState): string | undefined {
  return state.order[state.order.length - 1];
}
