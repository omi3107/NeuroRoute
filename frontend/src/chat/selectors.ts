// Read-only views of a Turn for the UI (pure, tested).

import type { Turn } from "./reducer";

export const WAKING_TEXT = "Waking the server… the free backend sleeps when idle; the first answer can take up to a minute.";

/** One line saying what NeuroRoute is doing right now. */
export function stageLabel(t: Turn): string {
  switch (t.status) {
    case "connecting":
      return "Connecting…";
    case "waking":
      return WAKING_TEXT;
    case "done":
      return "Done";
    case "error":
      return "Failed";
  }
  if (t.running.length) {
    const ids = t.running.map((k) => k.slice(k.indexOf(":") + 1));
    return `Running ${ids.join(", ")}…`;
  }
  const lastEsc = t.escalations[t.escalations.length - 1];
  if (lastEsc && t.plans.length <= lastEsc.to_plan) return `Escalating: ${lastEsc.reason}`;
  if (t.confidences.length > t.escalations.length) return "Checking confidence…";
  if (t.plans.length) return "Executing plan…";
  if (t.profile) return "Planning…";
  if (t.normalized) return "Estimating complexity…";
  return "Reading your message…";
}

/** Live totals from the steps seen so far (final totals win once they arrive). */
export function liveTotals(t: Turn): { cost: number; ms: number; tokensIn: number; tokensOut: number } {
  const tot = t.final?.trace?.totals;
  if (tot) return { cost: tot.cost_usd_est, ms: tot.ms, tokensIn: tot.tokens?.in ?? 0, tokensOut: tot.tokens?.out ?? 0 };
  let cost = 0,
    tokensIn = 0,
    tokensOut = 0;
  for (const s of t.steps) {
    cost += s.cost_usd_est || 0;
    tokensIn += s.tokens_in || 0;
    tokensOut += s.tokens_out || 0;
  }
  return { cost, ms: 0, tokensIn, tokensOut };
}

export type Band = "high" | "medium" | "low";

/** Confidence colour band: low if the backend flagged it, else by score. */
export function confidenceBand(score: number, low: boolean | undefined): Band {
  if (low || score < 0.5) return "low";
  return score < 0.75 ? "medium" : "high";
}
