import type { ReactNode } from "react";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import { computeMetrics, savingsText } from "../chat/metrics";
import type { Turn } from "../chat/reducer";
import { confidenceBand } from "../chat/selectors";
import { formatCost, formatMs, RELIABILITY_NOTE } from "../chat/thought";

function Stat({ label, value, hint, est, className }: { label: string; value: ReactNode; hint?: string; est?: boolean; className?: string }) {
  const tile = (
    <div className={cx("h-full rounded-2xl bg-background-secondary-default px-3 py-2.5 text-start", className)}>
      <dt className="flex items-center gap-1 text-caption-1-regular text-text-secondary">
        {label}
        {est && <span className="rounded bg-background-tertiary-default px-1 text-[9px] font-medium uppercase tracking-wide text-text-secondary">est.</span>}
      </dt>
      <dd className="mt-0.5 truncate text-body-semibold tabular-nums text-text-primary">{value}</dd>
    </div>
  );
  if (!hint) return tile;
  return (
    <TooltipTrigger>
      <button type="button" className="h-full rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring" aria-label={`${label}: ${hint}`}>
        {tile}
      </button>
      <Tooltip size="md" className="max-w-72">{hint}</Tooltip>
    </TooltipTrigger>
  );
}

/** One labelled horizontal bar, 0..max, coloured by a chart token. */
function Bar({ label, value, max, text, tone }: { label: string; value: number; max: number; text: string; tone: string }) {
  const pct = max > 0 ? Math.max(2, Math.min(100, (value / max) * 100)) : 0;
  return (
    <div className="grid grid-cols-[88px_1fr_auto] items-center gap-2 text-caption-1-regular">
      <span className="truncate text-text-secondary">{label}</span>
      <span className="h-2 overflow-hidden rounded-full bg-chart-track" aria-hidden>
        <span className={cx("block h-full rounded-full transition-[width] duration-500 ease-out", tone)} style={{ width: `${pct}%` }} />
      </span>
      <span className="tabular-nums text-text-primary">{text}</span>
    </div>
  );
}

const BAND_TEXT = { high: "text-green-600 dark:text-green-400", medium: "text-yellow-600 dark:text-yellow-400", low: "text-red-600 dark:text-red-400" };
const BAND_BAR = { high: "bg-green-500", medium: "bg-yellow-500", low: "bg-red-500" };

/** Live per-request metrics under the plan graph (T-08.04), with small bar visuals. */
export function MetricsPanel({ turn }: { turn?: Turn }) {
  if (!turn) {
    return <div className="text-body-2-regular text-text-secondary">No request yet. Numbers appear as soon as you ask.</div>;
  }
  const m = computeMetrics(turn);
  const over = m.ms !== null && m.latencyTargetMs !== null && m.ms > m.latencyTargetMs;
  const band = m.confidence === null ? null : confidenceBand(m.confidence, m.lowConfidence);
  const costMax = Math.max(m.costUsd, m.alwaysLargeUsd);
  const latMax = Math.max(m.ms ?? 0, m.latencyTargetMs ?? 0);
  return (
    <div className="space-y-3">
      <dl className="grid grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-2">
        <Stat label="Cost" est value={formatCost(m.costUsd)} hint="Shadow cost at published paid prices; free-tier calls are not billed" />
        <Stat
          label="Latency"
          value={m.ms === null ? (turn.status === "done" || turn.status === "error" ? "—" : "…") : <span className={cx(over && "text-yellow-600 dark:text-yellow-400")}>{formatMs(m.ms)}</span>}
          hint={m.latencyTargetMs ? `App target ${formatMs(m.latencyTargetMs)}` : undefined}
        />
        <Stat
          label="Reliability score"
          value={
            m.confidence === null ? "—" : (
              <span className={cx(band && BAND_TEXT[band])}>
                {m.confidence.toFixed(2)}
                {m.lowConfidence ? " (low)" : ""}
              </span>
            )
          }
          hint={RELIABILITY_NOTE}
        />
        <Stat label="Tokens" value={`${m.tokensIn} in · ${m.tokensOut} out`} />
        <Stat label="Plans" value={m.plans} />
        <Stat label="Escalations" value={<span className={cx(m.escalations > 0 && "text-yellow-600 dark:text-yellow-400")}>{m.escalations}</span>} />
      </dl>

      <div className="space-y-2 rounded-2xl border border-border-button-default p-3">
        <div className="flex items-baseline justify-between gap-2">
          <span className="text-caption-1-medium text-text-primary">vs always-large model</span>
          <span className={cx("text-caption-1-semibold tabular-nums", m.savingsPct !== null && (m.savingsPct >= 0 ? "text-green-600 dark:text-green-400" : "text-yellow-600 dark:text-yellow-400"))}>
            {savingsText(m)}
          </span>
        </div>
        <Bar label="NeuroRoute" value={m.costUsd} max={costMax} text={formatCost(m.costUsd)} tone="bg-chart-1" />
        <Bar label="Large only" value={m.alwaysLargeUsd} max={costMax} text={formatCost(m.alwaysLargeUsd)} tone="bg-chart-neutral" />
        {m.ms !== null && m.latencyTargetMs !== null && (
          <>
            <Bar label="Latency" value={m.ms} max={latMax} text={formatMs(m.ms)} tone={over ? "bg-yellow-500" : "bg-chart-4"} />
            <Bar label="App target" value={m.latencyTargetMs} max={latMax} text={formatMs(m.latencyTargetMs)} tone="bg-chart-neutral" />
          </>
        )}
        {m.confidence !== null && band && <Bar label="Reliability" value={m.confidence} max={1} text={m.confidence.toFixed(2)} tone={BAND_BAR[band]} />}
        <p className="pt-0.5 text-caption-2-regular text-text-secondary">Same token counts priced at the large-tier model. Estimates.</p>
      </div>
    </div>
  );
}
