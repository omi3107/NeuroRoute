import type { Turn } from "../chat/reducer";
import { liveTotals, stageLabel } from "../chat/selectors";
import { cn } from "../lib/cn";
import { LEGEND, PlanGraph } from "./PlanGraph";

/** Right panel: live plan graph (T-08.03) + metrics (full panel in T-08.04). */
export function RightPanel({ turn }: { turn?: Turn }) {
  const tot = turn ? liveTotals(turn) : undefined;
  return (
    <aside className="hidden w-96 shrink-0 flex-col gap-4 border-l border-line bg-panel p-4 lg:flex" aria-label="Live view">
      <div className="flex min-h-0 flex-1 flex-col rounded-xl border border-line bg-card">
        <div className="flex items-center justify-between px-4 pt-3">
          <div className="text-xs font-medium uppercase tracking-wide text-muted">Plan graph</div>
          {turn && turn.escalations.length > 0 && (
            <span className="rounded-full bg-warn/15 px-2 py-0.5 text-[10px] text-warn">escalated ×{turn.escalations.length}</span>
          )}
        </div>
        <div className="min-h-64 flex-1" aria-label="Plan graph">
          <PlanGraph turn={turn} />
        </div>
        <div className="flex flex-wrap gap-3 border-t border-line px-4 py-2 text-[10px] text-muted">
          {LEGEND.map(([s, c]) => (
            <span key={s} className="flex items-center gap-1">
              <span className={cn("h-2 w-2 rounded-full", c)} />
              {s}
            </span>
          ))}
        </div>
      </div>
      <div className="rounded-xl border border-line bg-card p-4">
        <div className="text-xs font-medium uppercase tracking-wide text-muted">Live metrics</div>
        {turn && tot ? (
          <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-muted">Status</dt>
              <dd className="truncate" title={stageLabel(turn)}>{stageLabel(turn)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Cost (est.)</dt>
              <dd>${tot.cost.toFixed(5)}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Tokens</dt>
              <dd>{tot.tokensIn + tot.tokensOut}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted">Latency</dt>
              <dd>{tot.ms ? `${Math.round(tot.ms)} ms` : "—"}</dd>
            </div>
          </dl>
        ) : (
          <div className="mt-3 text-sm text-muted">No request yet.</div>
        )}
      </div>
    </aside>
  );
}
