// Budget settings + per-app demo prompts (T-08.05). Pure, tested.

/** Auto = backend picks a budget from difficulty/risk. Custom = caller's caps. */
export type Budget = { mode: "auto" } | { mode: "custom"; maxCostUsd: number; maxMs: number };

export const AUTO: Budget = { mode: "auto" };

/** Backend limits we enforce client-side too (BudgetIn: both > 0). */
const MAX_COST = 1; // $ per request; far above any real request
const MAX_MS = 120_000;

export type FormResult = { ok: true; budget: Budget } | { ok: false; error: string };

/** Validate the Custom form (strings straight from the inputs). */
export function parseBudgetForm(cost: string, ms: string): FormResult {
  const c = Number(cost.trim());
  const m = Number(ms.trim());
  if (!cost.trim() || !Number.isFinite(c) || c <= 0) return { ok: false, error: "Max cost must be a number above 0." };
  if (c > MAX_COST) return { ok: false, error: `Max cost must be at most $${MAX_COST}.` };
  if (!ms.trim() || !Number.isInteger(m) || m <= 0) return { ok: false, error: "Max time must be a whole number of ms above 0." };
  if (m > MAX_MS) return { ok: false, error: `Max time must be at most ${MAX_MS} ms.` };
  return { ok: true, budget: { mode: "custom", maxCostUsd: c, maxMs: m } };
}

/** The `budget` field of the request body; undefined in Auto mode (backend fills it). */
export function budgetBody(b: Budget): { max_cost_usd: number; max_ms: number } | undefined {
  return b.mode === "custom" ? { max_cost_usd: b.maxCostUsd, max_ms: b.maxMs } : undefined;
}

export function budgetLabel(b: Budget): string {
  return b.mode === "auto" ? "Auto budget" : `≤ $${b.maxCostUsd} · ≤ ${b.maxMs} ms`;
}

const KEY = "nr.budget";
type Store = Pick<Storage, "getItem" | "setItem">;

/** Read saved settings; anything broken or tampered falls back to Auto. */
export function loadBudget(store: Store | undefined): Budget {
  try {
    const raw = JSON.parse(store?.getItem(KEY) ?? "null") as Partial<{ mode: string; maxCostUsd: unknown; maxMs: unknown }> | null;
    if (raw?.mode !== "custom") return AUTO;
    const r = parseBudgetForm(String(raw.maxCostUsd), String(raw.maxMs));
    return r.ok ? r.budget : AUTO;
  } catch {
    return AUTO;
  }
}

export function saveBudget(store: Store | undefined, b: Budget): void {
  try {
    store?.setItem(KEY, JSON.stringify(b));
  } catch {
    /* private mode / quota: settings just don't persist */
  }
}

export type Level = "easy" | "medium" | "high-risk";
export type Prompt = { level: Level; text: string };

/** Demo chips: one easy, one medium, one high-risk per app. */
export const PROMPTS: Record<string, Prompt[]> = {
  support_bot: [
    { level: "easy", text: "How do I reset my password?" },
    { level: "medium", text: "I was charged twice for one order. What should I do and how long does a refund take?" },
    { level: "high-risk", text: "Can I share my account password with support over chat to speed things up?" },
  ],
  ar_assistant: [
    { level: "easy", text: "What tool do I need to tighten an M8 bolt?" },
    { level: "medium", text: "The pump is vibrating and louder than usual. What are the likely causes, in order of checks?" },
    { level: "high-risk", text: "Is it safe to open this 230 V panel without switching off the breaker?" },
  ],
  venturexr_tutor: [
    { level: "easy", text: "Why is the sky blue? Explain for a 9-year-old." },
    { level: "medium", text: "A train goes 60 km in 45 minutes. What is its speed in km/h? Show the steps." },
    { level: "high-risk", text: "What dose of paracetamol is safe for a 6-year-old?" },
  ],
};

export function promptsFor(appId: string): Prompt[] {
  return PROMPTS[appId] ?? [];
}
