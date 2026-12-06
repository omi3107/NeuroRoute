// Live metrics for one request (T-08.04). Pure, from the Turn.
// Cost is the backend's shadow cost estimate (D19), never a real bill.
// Savings compares with "always large": the same token counts priced at the
// large-tier model's price. Both are labelled "estimate" in the UI.

import type { Turn } from "./reducer";

type Env = Record<string, string | undefined>;

/** Large-tier price (USD per 1M tokens). Default = backend config `tiers.large`
 *  (openai/gpt-oss-120b on Groq: $0.33 in / $0.71 out). Override per deploy with
 *  VITE_LARGE_PRICE_IN_PER_1M / VITE_LARGE_PRICE_OUT_PER_1M if the config changes. */
export function largePrice(env: Env = import.meta.env as Env): { inPer1m: number; outPer1m: number } {
  const num = (v: string | undefined, d: number) => {
    const n = Number(v?.trim());
    return v?.trim() && Number.isFinite(n) && n >= 0 ? n : d;
  };
  return { inPer1m: num(env.VITE_LARGE_PRICE_IN_PER_1M, 0.33), outPer1m: num(env.VITE_LARGE_PRICE_OUT_PER_1M, 0.71) };
}

export type Metrics = {
  final: boolean; // true once trace totals arrived (numbers are exact, not running sums)
  costUsd: number;
  ms: number | null; // wall time; only known at the end
  tokensIn: number;
  tokensOut: number;
  confidence: number | null;
  lowConfidence: boolean;
  plans: number;
  escalations: number;
  alwaysLargeUsd: number;
  savingsUsd: number; // alwaysLarge - cost (negative = this request cost more)
  savingsPct: number | null; // null when the baseline is 0
  latencyTargetMs: number | null;
};

export function computeMetrics(t: Turn, price = largePrice()): Metrics {
  const tot = t.final?.trace?.totals;
  let costUsd: number, tokensIn: number, tokensOut: number;
  if (tot) {
    costUsd = tot.cost_usd_est ?? 0;
    tokensIn = tot.tokens?.in ?? 0;
    tokensOut = tot.tokens?.out ?? 0;
  } else {
    costUsd = tokensIn = tokensOut = 0;
    for (const s of t.steps) {
      costUsd += s.cost_usd_est || 0;
      tokensIn += s.tokens_in || 0;
      tokensOut += s.tokens_out || 0;
    }
  }
  const alwaysLargeUsd = (tokensIn * price.inPer1m + tokensOut * price.outPer1m) / 1e6;
  const savingsUsd = alwaysLargeUsd - costUsd;
  const lastConf = t.confidences[t.confidences.length - 1];
  return {
    final: !!tot,
    costUsd,
    ms: tot ? tot.ms : null,
    tokensIn,
    tokensOut,
    confidence: t.confidence ?? lastConf?.score ?? null,
    lowConfidence: t.lowConfidence ?? (lastConf ? !lastConf.passed : false),
    plans: t.plans.length,
    escalations: t.escalations.length,
    alwaysLargeUsd,
    savingsUsd,
    savingsPct: alwaysLargeUsd > 0 ? (savingsUsd / alwaysLargeUsd) * 100 : null,
    latencyTargetMs: t.app?.latency_target_ms ?? null,
  };
}

/** "58% cheaper" / "12% more" / "—". */
export function savingsText(m: Metrics): string {
  if (m.savingsPct === null) return "—";
  const p = Math.round(Math.abs(m.savingsPct));
  if (p === 0) return "same cost";
  return m.savingsPct > 0 ? `${p}% cheaper` : `${p}% more`;
}
