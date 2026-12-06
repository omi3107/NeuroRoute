import {
  RiArrowDownSLine,
  RiArrowUpDoubleLine,
  RiBookOpenLine,
  RiCpuLine,
  RiDashboard3Line,
  RiErrorWarningLine,
  RiFileTextLine,
  RiFlowChart,
  RiGlobalLine,
  RiSearchLine,
  RiShieldCheckLine,
  RiStopCircleLine,
} from "@remixicon/react";
import { useState, type ComponentType } from "react";
import { GuideBridge, LogRow, ShimmerText, useLogMotion, WorkingRow } from "@/components/application/agent-log/agent-log";
import { Chip } from "@/components/base/badges/chip";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import { safeUrl } from "../chat/citations";
import type { Turn } from "../chat/reducer";
import { confidenceBand, stageLabel, type Band } from "../chat/selectors";
import { formatCost, formatMs, RELIABILITY_NOTE, thoughtItems, thoughtSummary, type ThoughtItem, type ThoughtState } from "../chat/thought";
import type { Source } from "../chat/types";
import { splitLabel } from "../lib/logLabel";
import { markLetter, shownSources, sourceHost } from "../lib/sources";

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

type Icon = ComponentType<{ className?: string }>;

const KIND_ICON: Record<ThoughtItem["kind"], Icon> = {
  pre: RiSearchLine,
  estimate: RiDashboard3Line,
  plan: RiFlowChart,
  step: RiCpuLine,
  confidence: RiShieldCheckLine,
  escalate: RiArrowUpDoubleLine,
  stop: RiStopCircleLine,
};

const STATE_TONE: Record<ThoughtState, string> = {
  running: "text-accent-500",
  done: "text-foreground-icon-secondary",
  ok: "text-green-600 dark:text-green-400",
  warn: "text-yellow-600 dark:text-yellow-400",
  failed: "text-red-600 dark:text-red-400",
};

/** The "searched for <query>" pill of Web Search, here the plan / estimate / reason. */
function Query({ children, tone }: { children: string; tone?: "warn" }) {
  return (
    <span
      className={cx(
        "min-w-0 truncate rounded-md px-1.5 py-px font-mono text-caption-1-regular",
        tone === "warn" ? "bg-status-yellow-background text-status-yellow-text" : "bg-background-secondary-default text-text-primary",
      )}
    >
      {children}
    </span>
  );
}

function Meta({ it }: { it: ThoughtItem }) {
  if (it.costUsd === undefined && it.ms === undefined) return null;
  return (
    <span className="ms-auto shrink-0 ps-2 text-caption-1-regular tabular-nums text-text-secondary">
      {[it.costUsd !== undefined ? formatCost(it.costUsd) : null, it.ms !== undefined ? formatMs(it.ms) : null].filter(Boolean).join(" · ")}
    </span>
  );
}

function StepRow({ it }: { it: ThoughtItem }) {
  const Icon = it.state === "failed" ? RiErrorWarningLine : KIND_ICON[it.kind];
  const { head, query } = splitLabel(it.label);
  const running = it.state === "running";
  return (
    <div className="py-1">
      <div className="flex min-w-0 items-center gap-1.5">
        <Icon className={cx("size-4 shrink-0", STATE_TONE[it.state])} aria-hidden />
        <span className={cx("text-body-2-medium", query ? "shrink-0" : "min-w-0 break-words", it.state === "failed" ? "text-text-error-primary" : "text-text-primary")}>
          {running ? <ShimmerText>{head}</ShimmerText> : head}
        </span>
        {query && <Query tone={it.kind === "escalate" || it.state === "warn" ? "warn" : undefined}>{query}</Query>}
        <Meta it={it} />
      </div>
      {it.detail && <div className="ms-[22px] break-words text-caption-1-regular text-text-secondary">{it.detail}</div>}
    </div>
  );
}

/** Overlapping round marks, one per source (Web Search's "site marks"). */
function Marks({ sources }: { sources: Source[] }) {
  return (
    <span className="flex -space-x-1.5" aria-hidden>
      {sources.slice(0, 4).map((s) => (
        <span
          key={s.n}
          className="grid size-[18px] place-items-center rounded-full border border-background-primary-default bg-accent-50 text-[9px] font-semibold text-accent-700 dark:bg-accent-950 dark:text-accent-300"
        >
          {s.kind === "web" ? markLetter(sourceHost(s)) : <RiFileTextLine className="size-2.5" />}
        </span>
      ))}
    </span>
  );
}

/** Last branch: what the answer read, then each source on its own nested branch. */
function SourcesRow({ sources, reduce }: { sources: Source[]; reduce: boolean }) {
  return (
    <div className="py-1">
      <div className="flex min-w-0 items-center gap-1.5">
        <RiBookOpenLine className="size-4 shrink-0 text-foreground-icon-secondary" aria-hidden />
        <span className="text-body-2-medium text-text-primary">
          Read {sources.length} source{sources.length === 1 ? "" : "s"}
        </span>
        <Marks sources={sources} />
      </div>
      <div className="relative">
        <GuideBridge height={6} offset={7} reduce={reduce} />
        <ol className="ms-[7px] mt-1">
          {sources.map((s, i) => {
            const url = safeUrl(s.url);
            const host = sourceHost(s);
            const body = (
              <>
                <span className="grid size-4 shrink-0 place-items-center rounded-full bg-accent-50 text-[8px] font-semibold text-accent-700 dark:bg-accent-950 dark:text-accent-300" aria-hidden>
                  {s.kind === "web" ? markLetter(host) : <RiFileTextLine className="size-2.5" />}
                </span>
                <span className="min-w-0 truncate text-caption-1-medium text-text-primary">{s.title}</span>
                <span className="shrink-0 truncate text-caption-1-regular text-text-secondary">{host}</span>
                {s.kind === "web" && <RiGlobalLine className="size-3 shrink-0 text-foreground-icon-tertiary" aria-hidden />}
              </>
            );
            return (
              <LogRow key={s.n} first={false} last={i === sources.length - 1} reduce={reduce}>
                {url ? (
                  <a href={url} target="_blank" rel="noopener noreferrer" className="flex min-w-0 items-center gap-1.5 rounded-md py-1 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-border-focus-ring">
                    {body}
                  </a>
                ) : (
                  <div className="flex min-w-0 items-center gap-1.5 py-1">{body}</div>
                )}
              </LogRow>
            );
          })}
        </ol>
      </div>
    </div>
  );
}

/** "How NeuroRoute thought": a Web-Search-style log (BoardUI free agent-log engine). */
export function ThoughtStrip({ t, defaultOpen = false }: { t: Turn; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const reduce = useLogMotion();
  const items = thoughtItems(t);
  const sum = thoughtSummary(t);
  const live = t.status !== "done" && t.status !== "error";
  const isOpen = open || live;
  const sources = t.status === "done" ? shownSources(t.sources) : [];
  if (!items.length) return null;
  const rows = items.length + (sources.length ? 1 : 0);
  return (
    <div className="mt-3">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={isOpen}
        disabled={live}
        className="group -ms-1 flex max-w-full flex-wrap items-center gap-x-2 gap-y-0.5 rounded-lg px-1 py-0.5 text-start outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring"
      >
        <span className="text-body-2-medium text-text-secondary transition-colors group-hover:text-text-primary group-disabled:group-hover:text-text-secondary">
          {live ? <ShimmerText>How NeuroRoute is thinking</ShimmerText> : "How NeuroRoute thought"}
        </span>
        <span className="flex items-center gap-1.5 whitespace-nowrap text-caption-1-regular tabular-nums text-text-secondary">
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
        <div className="nr-log mt-1 ps-1.5">
          <ol aria-label="Reasoning steps">
            {items.map((it, i) => (
              <LogRow key={it.key} first={i === 0} last={i === rows - 1} reduce={reduce}>
                <StepRow it={it} />
              </LogRow>
            ))}
            {sources.length > 0 && (
              <LogRow key="sources" first={items.length === 0} last reduce={reduce}>
                <SourcesRow sources={sources} reduce={reduce} />
              </LogRow>
            )}
          </ol>
          {/* Tail "still going" line, unless a step row is already shimmering. */}
          {live && !items.some((it) => it.state === "running") && <WorkingRow label={stageLabel(t)} reduce={reduce} className="ps-4" />}
        </div>
      )}
    </div>
  );
}
