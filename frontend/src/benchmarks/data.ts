// Eval report JSON (eval/results/<run>-report/report.json) -> chart/table data. Pure, tested.

export type SystemStats = {
  system: string;
  items: number;
  scored: number;
  correct: number;
  accuracy: number;
  cost_usd_est: number;
  cost_per_item: number;
  p50_ms: number;
  p95_ms: number;
  escalation_rate: number;
  errors: number;
};

export type Bucket = { lo: number; hi: number; n: number; mean_confidence: number | null; accuracy: number | null };

export type FairCost = { tier_model: string; fallback_items: number; fair_cost_per_item: number };

export type Report = {
  name: string;
  split: string;
  table: SystemStats[];
  savings?: Record<string, { vs: string; saving_pct: number; accuracy_delta: number }>;
  /** Fixed systems re-priced at their tier's own model (fallbacks were pricier), D84. */
  fair_cost?: Record<string, FairCost>;
  calibration?: { system: string; n: number; ece: number | null; status: string; note: string; buckets: Bucket[] };
};

export const SYSTEM_LABEL: Record<string, string> = {
  neuroroute: "NeuroRoute",
  fixed_a: "Fixed A (always large)",
  fixed_b: "Fixed B (always small)",
};
export const label = (s: string) => SYSTEM_LABEL[s] ?? s;

const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);

/** Check the shape we rely on; returns an error string instead of crashing the page. */
export function parseReport(raw: unknown): { ok: true; report: Report } | { ok: false; error: string } {
  const r = raw as Partial<Report> | null;
  if (!r || typeof r !== "object") return { ok: false, error: "Report is not an object." };
  if (typeof r.name !== "string" || typeof r.split !== "string") return { ok: false, error: "Report has no name/split." };
  if (!Array.isArray(r.table) || r.table.length === 0) return { ok: false, error: "Report has no systems." };
  for (const s of r.table) {
    if (typeof s?.system !== "string" || !isNum(s.accuracy) || !isNum(s.cost_per_item)) {
      return { ok: false, error: "A system row is missing accuracy or cost." };
    }
  }
  return { ok: true, report: r as Report };
}

/** Points for the cost-vs-accuracy scatter: x = $/1k requests, y = accuracy %. */
export function costAccuracyPoints(r: Report) {
  return r.table.map((s) => ({
    system: s.system,
    name: label(s.system),
    costPer1k: round(s.cost_per_item * 1000, 4),
    accuracyPct: round(s.accuracy * 100, 1),
  }));
}

/** Calibration buckets with data (empty ones dropped), as % for the chart. */
export function calibrationPoints(r: Report) {
  return (r.calibration?.buckets ?? [])
    .filter((b) => b.n > 0 && isNum(b.mean_confidence) && isNum(b.accuracy))
    .map((b) => ({ range: `${b.lo.toFixed(1)}–${b.hi.toFixed(1)}`, confidencePct: round(b.mean_confidence! * 100, 1), accuracyPct: round(b.accuracy! * 100, 1), n: b.n }));
}

/** One honest sentence per baseline: negative saving = NeuroRoute cost more. */
export function savingsLines(r: Report): string[] {
  return Object.values(r.savings ?? {}).map((s) => {
    const cost = s.saving_pct >= 0 ? `${round(s.saving_pct, 1)}% cheaper` : `${round(-s.saving_pct, 1)}% more expensive`;
    const pp = round(s.accuracy_delta * 100, 1);
    const acc = pp === 0 ? "same accuracy" : `${pp > 0 ? "+" : ""}${pp} pts accuracy`;
    return `vs ${label(s.vs)}: ${cost}, ${acc}`;
  });
}

/** NeuroRoute's saving vs a fixed system at that system's fair price; null when
 * the report has no fair cost for it or no fallbacks changed its price. */
export function fairSaving(r: Report, vs: string): { pct: number; fairPerItem: number; fallbackItems: number; tierModel: string } | null {
  const f = r.fair_cost?.[vs];
  const nr = r.table.find((s) => s.system === "neuroroute");
  if (!f || !nr || !isNum(f.fair_cost_per_item) || f.fair_cost_per_item <= 0 || !(f.fallback_items > 0)) return null;
  return {
    pct: round((1 - nr.cost_per_item / f.fair_cost_per_item) * 100, 1),
    fairPerItem: f.fair_cost_per_item,
    fallbackItems: f.fallback_items,
    tierModel: f.tier_model,
  };
}

export const PLAIN_NAME: Record<string, string> = { fixed_a: "Always-large", fixed_b: "Always-small" };

export type Comparison = { vs: string; title: string; headline: string; cheaper: boolean; accuracy: string; note?: string };

/** One number per baseline. Cheaper -> "41% cheaper" (at the baseline's own model
 * price when fallbacks inflated it); dearer -> "~3.2x cost" (multiples read easier
 * than "218% higher"). */
export function comparisons(r: Report): Comparison[] {
  return Object.values(r.savings ?? {}).map((s) => {
    const fair = fairSaving(r, s.vs);
    const useFair = fair !== null && fair.pct >= 0;
    const pct = useFair ? fair.pct : s.saving_pct;
    const cheaper = pct >= 0;
    const pp = round(s.accuracy_delta * 100, 1);
    return {
      vs: s.vs,
      title: `vs ${PLAIN_NAME[s.vs] ?? label(s.vs)}`,
      headline: cheaper ? `${Math.round(pct)}% cheaper` : `~${round(1 - s.saving_pct / 100, 1)}× cost`,
      cheaper,
      accuracy: pp === 0 ? "same accuracy" : `${pp > 0 ? "+" : ""}${pp} pts accuracy`,
      note: useFair ? `priced at ${fair.tierModel} (its own model)` : undefined,
    };
  });
}

/** The one-line story, only when the numbers really say it. */
export function summary(r: Report): string | null {
  const nr = r.table.find((s) => s.system === "neuroroute");
  const big = r.savings?.fixed_a;
  const small = r.savings?.fixed_b;
  const smallRow = r.table.find((s) => s.system === "fixed_b");
  if (!nr || !big || !small || !smallRow) return null;
  const bigCheaper = (fairSaving(r, "fixed_a")?.pct ?? big.saving_pct) >= 0;
  if (!bigCheaper || big.accuracy_delta <= 0 || small.accuracy_delta <= 0) return null;
  const extra = round((nr.cost_per_item - smallRow.cost_per_item) * 1000, 2);
  return `NeuroRoute is better than the big model and cheaper, and much more accurate than the small model for a small extra cost (about $${extra} per 1,000 requests).`;
}

/** Display rows for the metrics table. */
export function tableRows(r: Report) {
  return r.table.map((s) => ({
    system: label(s.system),
    accuracy: `${round(s.accuracy * 100, 1)}%`,
    correct: `${s.correct}/${s.scored}${s.scored < s.items ? ` (${s.items - s.scored} unscored)` : ""}`,
    costPerItem: `$${s.cost_per_item.toFixed(5)}`,
    fairCostPerItem: (r.fair_cost?.[s.system]?.fallback_items ?? 0) > 0 ? `$${r.fair_cost![s.system].fair_cost_per_item.toFixed(5)}` : "—",
    p50: fmtS(s.p50_ms),
    p95: fmtS(s.p95_ms),
    escalation: `${round(s.escalation_rate * 100, 1)}%`,
    errors: String(s.errors ?? 0),
  }));
}

const fmtS = (ms: number) => (isNum(ms) ? `${(ms / 1000).toFixed(1)} s` : "—");
function round(x: number, d: number) {
  const f = 10 ** d;
  return Math.round(x * f) / f;
}
