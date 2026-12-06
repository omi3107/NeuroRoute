import type { Turn } from "../chat/reducer";
import { liveTotals, stageLabel } from "../chat/selectors";

/** Right panel shell. The React Flow graph (T-08.03) and full metrics (T-08.04) go here. */
export function RightPanel({ turn }: { turn?: Turn }) {
  const tot = turn ? liveTotals(turn) : undefined;
  return (
    <aside className="hidden w-80 shrink-0 flex-col gap-4 border-l border-line bg-panel p-4 lg:flex" aria-label="Live view">
      <div className="rounded-xl border border-line bg-card p-4">
        <div className="text-xs font-medium uppercase tracking-wide text-muted">Plan graph</div>
        <div className="mt-3 grid h-48 place-items-center rounded-lg border border-dashed border-line text-sm text-muted">
          {turn ? `${turn.plans.length} plan(s) · ${turn.steps.length} step(s)` : "Send a message to see the route"}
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
