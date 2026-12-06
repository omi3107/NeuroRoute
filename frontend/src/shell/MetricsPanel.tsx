import type { ReactNode } from "react";
import { computeMetrics, savingsText } from "../chat/metrics";
import type { Turn } from "../chat/reducer";
import { confidenceBand } from "../chat/selectors";
import { formatCost, formatMs, RELIABILITY_NOTE } from "../chat/thought";
import { cn } from "../lib/cn";

function Stat({ label, value, hint, est, className }: { label: string; value: ReactNode; hint?: string; est?: boolean; className?: string }) {
  return (
    <div className={cn("rounded-lg bg-black/20 px-3 py-2", className)} title={hint}>
      <dt className="flex items-center gap-1 text-[11px] text-muted">
        {label}
        {est && <span className="rounded bg-white/5 px-1 text-[9px] uppercase tracking-wide">estimate</span>}
      </dt>
      <dd className="mt-0.5 truncate text-sm font-medium tabular-nums">{value}</dd>
    </div>
  );
}

const BAND_TEXT = { high: "text-ok", medium: "text-warn", low: "text-bad" };

/** Live per-request metrics under the plan graph (T-08.04). */
export function MetricsPanel({ turn }: { turn?: Turn }) {
  if (!turn) {
    return <div className="text-sm text-muted">No request yet.</div>;
  }
  const m = computeMetrics(turn);
  const over = m.ms !== null && m.latencyTargetMs !== null && m.ms > m.latencyTargetMs;
  const band = m.confidence === null ? null : confidenceBand(m.confidence, m.lowConfidence);
  return (
    <dl className="grid grid-cols-2 gap-2">
      <Stat label="Cost" est value={formatCost(m.costUsd)} hint="Shadow cost at published paid prices; free-tier calls are not billed" />
      <Stat
        label="Latency"
        value={m.ms === null ? "…" : <span className={cn(over && "text-warn")}>{formatMs(m.ms)}</span>}
        hint={m.latencyTargetMs ? `App target ${formatMs(m.latencyTargetMs)}` : undefined}
      />
      <Stat label="Tokens" value={`${m.tokensIn} in · ${m.tokensOut} out`} />
      <Stat
        label="Reliability score"
        value={m.confidence === null ? "—" : <span className={cn(band && BAND_TEXT[band])}>{m.confidence.toFixed(2)}{m.lowConfidence ? " (low)" : ""}</span>}
        hint={RELIABILITY_NOTE}
      />
      <Stat
        label="vs always-large"
        est
        className="col-span-2"
        value={
          <span className={cn(m.savingsPct !== null && (m.savingsPct >= 0 ? "text-ok" : "text-warn"))}>
            {savingsText(m)}
            {m.savingsPct !== null && <span className="ml-2 text-xs font-normal text-muted">large-only ≈ {formatCost(m.alwaysLargeUsd)}</span>}
          </span>
        }
        hint="Same token counts priced at the large-tier model's price"
      />
      <Stat label="Plans" value={m.plans} />
      <Stat label="Escalations" value={<span className={cn(m.escalations > 0 && "text-warn")}>{m.escalations}</span>} />
    </dl>
  );
}
