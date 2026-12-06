import { RiArrowDownSLine, RiLightbulbFlashLine } from "@remixicon/react";
import { useState } from "react";
import { Chip } from "@/components/base/badges/chip";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import type { Turn } from "../chat/reducer";
import { confidenceBand, type Band } from "../chat/selectors";
import { formatCost, formatMs, RELIABILITY_NOTE, thoughtItems, thoughtSummary, type ThoughtState } from "../chat/thought";

const BAND: Record<Band, ["lime" | "yellow" | "rose", string, string]> = {
  high: ["lime", "High", "bg-green-500"],
  medium: ["yellow", "Medium", "bg-yellow-500"],
  low: ["rose", "Low", "bg-red-500"],
};

/** Green / amber / red reliability chip. Tooltip says it is not a probability. */
export function ConfidenceBadge({ score, low, note }: { score: number; low?: boolean; note?: string }) {
  const band = confidenceBand(score, low);
  const [color, name, dot] = BAND[band];
  return (
    <TooltipTrigger>
      <button type="button" className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring" aria-label={`${name} reliability score ${score.toFixed(2)}`}>
        <Chip color={color} variant="caption" className="gap-1.5">
          <span className={cx("size-1.5 rounded-full", dot)} aria-hidden />
          reliability score {score.toFixed(2)}
        </Chip>
      </button>
      <Tooltip size="md" className="max-w-72">{note || RELIABILITY_NOTE}</Tooltip>
    </TooltipTrigger>
  );
}

const DOT: Record<ThoughtState, string> = {
  running: "bg-accent-500 animate-pulse",
  done: "bg-neutral-400",
  ok: "bg-green-500",
  warn: "bg-yellow-500",
  failed: "bg-red-500",
};

/** "How NeuroRoute thought": collapsible timeline of steps, reasons, cost and time. */
export function ThoughtStrip({ t, defaultOpen = false }: { t: Turn; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const items = thoughtItems(t);
  const sum = thoughtSummary(t);
  const live = t.status !== "done" && t.status !== "error";
  const isOpen = open || live;
  if (!items.length) return null;
  return (
    <div className="mt-3 overflow-hidden rounded-2xl border border-border-button-default bg-background-primary-default">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={isOpen}
        disabled={live}
        className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 px-3 py-2 text-start text-caption-1-medium text-text-secondary outline-none hover:bg-background-primary-hover focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-border-focus-ring disabled:hover:bg-transparent"
      >
        <span className="flex items-center gap-1.5 text-text-primary">
          <RiLightbulbFlashLine className="size-4 text-foreground-icon-secondary" aria-hidden />
          How NeuroRoute thought
        </span>
        <span className="flex flex-wrap items-center gap-x-2 whitespace-nowrap tabular-nums">
          <span>{sum.steps} steps</span>
          <span aria-hidden>·</span>
          <span>{formatCost(sum.costUsd)}</span>
          <span aria-hidden>·</span>
          <span>{formatMs(sum.ms)}</span>
          {sum.escalations > 0 && (
            <Chip color="yellow" variant="caption" className="py-0">
              escalated ×{sum.escalations}
            </Chip>
          )}
          {!live && <RiArrowDownSLine className={cx("size-4 transition-transform", isOpen && "rotate-180")} aria-hidden />}
        </span>
      </button>
      {isOpen && (
        <ol className="relative space-y-2.5 border-t border-separator-border px-3 py-3">
          {items.map((it) => (
            <li key={it.key} className={cx("flex gap-3 text-caption-1-regular", it.kind === "escalate" && "-mx-1 rounded-lg bg-status-yellow-background p-2")}>
              <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", DOT[it.state])} />
              <div className="min-w-0 flex-1">
                <div className={cx("break-words text-caption-1-medium", it.state === "failed" ? "text-text-error-primary" : "text-text-primary")}>{it.label}</div>
                {it.detail && <div className="break-words text-text-secondary">{it.detail}</div>}
              </div>
              {(it.costUsd !== undefined || it.ms !== undefined) && (
                <div className="shrink-0 text-end tabular-nums text-text-secondary">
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
