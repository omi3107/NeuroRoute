import { useState } from "react";
import type { Turn } from "../chat/reducer";
import { confidenceBand, type Band } from "../chat/selectors";
import { formatCost, formatMs, RELIABILITY_NOTE, thoughtItems, thoughtSummary, type ThoughtState } from "../chat/thought";
import { cn } from "../lib/cn";

const BAND: Record<Band, [string, string]> = {
  high: ["bg-ok/15 text-ok ring-ok/30", "High"],
  medium: ["bg-warn/15 text-warn ring-warn/30", "Medium"],
  low: ["bg-bad/15 text-bad ring-bad/30", "Low"],
};

/** Green / amber / red reliability badge. Tooltip says it is not a probability. */
export function ConfidenceBadge({ score, low, note }: { score: number; low?: boolean; note?: string }) {
  const band = confidenceBand(score, low);
  return (
    <span
      className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1", BAND[band][0])}
      title={note || RELIABILITY_NOTE}
      aria-label={`${BAND[band][1]} reliability score ${score.toFixed(2)}`}
    >
      <span className="h-1.5 w-1.5 rounded-full bg-current" />
      reliability score {score.toFixed(2)}
    </span>
  );
}

const DOT: Record<ThoughtState, string> = {
  running: "bg-accent animate-pulse",
  done: "bg-muted",
  ok: "bg-ok",
  warn: "bg-warn",
  failed: "bg-bad",
};

/** "How NeuroRoute thought": collapsible list of steps, reasons, cost and time. */
export function ThoughtStrip({ t, defaultOpen = false }: { t: Turn; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const items = thoughtItems(t);
  const sum = thoughtSummary(t);
  const live = t.status !== "done" && t.status !== "error";
  const isOpen = open || live;
  if (!items.length) return null;
  return (
    <div className="mt-3 rounded-lg border border-line bg-black/20">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={isOpen}
        disabled={live}
        className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2 text-left text-xs text-muted hover:text-fg disabled:hover:text-muted"
      >
        <span className="font-medium">How NeuroRoute thought</span>
        <span className="flex flex-wrap items-center gap-x-2 whitespace-nowrap tabular-nums">
          <span>{sum.steps} steps</span>
          <span>{formatCost(sum.costUsd)}</span>
          <span>{formatMs(sum.ms)}</span>
          {sum.escalations > 0 && <span className="text-warn">escalated ×{sum.escalations}</span>}
          {!live && <span aria-hidden>{isOpen ? "▴" : "▾"}</span>}
        </span>
      </button>
      {isOpen && (
        <ol className="space-y-2 border-t border-line px-3 py-3">
          {items.map((it) => (
            <li key={it.key} className={cn("flex gap-3 text-xs", it.kind === "escalate" && "rounded-md bg-warn/10 p-2 -mx-1")}>
              <span className={cn("mt-1 h-2 w-2 shrink-0 rounded-full", DOT[it.state])} />
              <div className="min-w-0 flex-1">
                <div className={cn("break-words", it.state === "failed" ? "text-bad" : "text-fg")}>{it.label}</div>
                {it.detail && <div className="break-words text-muted">{it.detail}</div>}
              </div>
              {(it.costUsd !== undefined || it.ms !== undefined) && (
                <div className="shrink-0 text-right tabular-nums text-muted">
                  {it.costUsd !== undefined && <div>{formatCost(it.costUsd)}</div>}
                  {it.ms !== undefined && <div>{formatMs(it.ms)}</div>}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
