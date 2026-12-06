import { RiCloseLine, RiCollapseDiagonalLine, RiExpandDiagonalLine, RiFlowChart } from "@remixicon/react";
import { Relay } from "@lucasmarkes/hairline/react";
import { useEffect, useRef, type PointerEvent as RPointerEvent } from "react";
import { Chip } from "@/components/base/badges/chip";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Drawer, DrawerHeader } from "@/components/base/drawer/drawer";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import type { Turn } from "../chat/reducer";
import { clampPanelWidth, keyResize, PANEL_MIN } from "../lib/panel";
import type { Theme } from "../lib/theme";
import { MetricsPanel } from "./MetricsPanel";
import { LEGEND, PlanGraph } from "./PlanGraph";

/** Graph (most of the height) + legend + metrics card (scrolls if it does not fit). */
function PlanContent({ turn, theme }: { turn?: Turn; theme: Theme }) {
  const hasGraph = !!turn && (!!turn.profile || turn.plans.length > 0);
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 px-3 pb-3">
      <div className="relative flex min-h-[260px] flex-[7] flex-col overflow-hidden rounded-2xl border border-border-button-default bg-background-primary-default">
        <div className="pointer-events-none absolute start-3 top-3 z-10">
          <EscalatedChip turn={turn} />
        </div>
        <div className="min-h-0 flex-1" aria-label="Plan graph" role="img">
          {hasGraph ? (
            <PlanGraph turn={turn} theme={theme} />
          ) : (
            <div className="grid h-full place-items-center p-4 text-center">
              <div className="flex flex-col items-center">
                <div className="nr-hairline w-full max-w-64" aria-hidden>
                  <Relay intensity={0.6} label="Routes lighting hop by hop" />
                </div>
                <p className="text-body-2-regular text-text-secondary">{!turn ? "Send a message to see the route NeuroRoute picks." : turn.status === "error" ? "The request failed before a route was built." : turn.status === "done" ? "No route for this answer (e.g. a cached reply)." : "Estimating…"}</p>
              </div>
            </div>
          )}
        </div>
        <div className="flex flex-wrap gap-x-3 gap-y-1 border-t border-separator-border px-3 py-2 text-caption-2-regular text-text-secondary">
          {LEGEND.map(([s, c]) => (
            <span key={s} className="flex items-center gap-1.5 capitalize">
              <span className={cx("size-2 rounded-full", c)} aria-hidden />
              {s}
            </span>
          ))}
        </div>
      </div>
      <section className="min-h-[150px] flex-[3] overflow-y-auto rounded-2xl border border-border-button-default bg-background-primary-default p-3" aria-label="Live metrics">
        <h3 className="mb-2 text-caption-1-semibold text-text-primary">Live metrics</h3>
        <MetricsPanel turn={turn} />
      </section>
    </div>
  );
}

function EscalatedChip({ turn }: { turn?: Turn }) {
  if (!turn || !turn.escalations.length) return null;
  return (
    <Chip color="yellow" variant="caption">
      escalated ×{turn.escalations.length}
    </Chip>
  );
}

type Props = {
  turn?: Turn;
  theme: Theme;
  width: number;
  onWidth: (w: number) => void;
  onWidthDone: (w: number) => void;
  expanded: boolean;
  onExpand: () => void;
  onClose: () => void;
};

/** Desktop right panel (xl+): drag the left edge to resize, expand to take the chat's space, close. */
export function RightPanel({ turn, theme, width, onWidth, onWidthDone, expanded, onExpand, onClose }: Props) {
  const drag = useRef<{ x: number; w: number } | null>(null);
  const latest = useRef(width);
  latest.current = width;

  // Re-clamp when the window shrinks so the chat keeps its room.
  useEffect(() => {
    const on = () => onWidth(clampPanelWidth(latest.current, window.innerWidth));
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, [onWidth]);

  const down = (e: RPointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { x: e.clientX, w: width };
  };
  const move = (e: RPointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    onWidth(clampPanelWidth(drag.current.w + (drag.current.x - e.clientX), window.innerWidth));
  };
  const up = () => {
    if (!drag.current) return;
    drag.current = null;
    onWidthDone(latest.current);
  };

  return (
    <aside
      className={cx(
        "relative hidden min-w-0 shrink-0 flex-col overflow-hidden rounded-3xl border border-border-button-default bg-background-secondary-default/60 shadow-xs xl:flex",
        expanded && "flex-1",
      )}
      style={expanded ? undefined : { width }}
      aria-label="Live view"
    >
      {!expanded && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize plan panel"
          aria-valuemin={PANEL_MIN}
          aria-valuenow={width}
          tabIndex={0}
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
          onKeyDown={(e) => {
            const w = keyResize(width, e.key, window.innerWidth);
            if (w === null) return;
            e.preventDefault();
            onWidth(w);
            onWidthDone(w);
          }}
          className="group absolute inset-y-0 start-0 z-20 w-2 cursor-col-resize outline-none"
        >
          <span className="absolute inset-y-6 start-0.5 w-0.5 rounded-full bg-transparent transition-colors group-hover:bg-accent-400 group-focus-visible:bg-accent-500" />
        </div>
      )}
      <header className="flex items-center gap-2 px-4 pb-2 pt-3">
        <RiFlowChart className="size-5 text-foreground-icon-secondary" aria-hidden />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-headline-semibold text-text-primary">Model / tool plan</h2>
          <p className="truncate text-caption-1-regular text-text-secondary">The route NeuroRoute built for the last question</p>
        </div>
        <TooltipTrigger>
          <IconButton icon={expanded ? RiCollapseDiagonalLine : RiExpandDiagonalLine} size="small" onClick={onExpand} aria-label={expanded ? "Restore panel size" : "Expand panel"} aria-pressed={expanded} />
          <Tooltip placement="bottom">{expanded ? "Restore" : "Expand"}</Tooltip>
        </TooltipTrigger>
        <TooltipTrigger>
          <IconButton icon={RiCloseLine} size="small" onClick={onClose} aria-label="Close plan panel" />
          <Tooltip placement="bottom">Close</Tooltip>
        </TooltipTrigger>
      </header>
      <PlanContent turn={turn} theme={theme} />
    </aside>
  );
}

/** Below xl the same content opens as a bottom sheet (BoardUI Drawer). */
export function RouteSheet({ open, onOpenChange, turn, theme }: { open: boolean; onOpenChange: (o: boolean) => void; turn?: Turn; theme: Theme }) {
  return (
    <Drawer isOpen={open} onOpenChange={onOpenChange} placement="bottom" aria-label="Model / tool plan" className="flex flex-col">
      <DrawerHeader title="Model / tool plan" description="The route for the last question, with live metrics." />
      <div className="flex h-[70vh] min-h-0 flex-col pt-1">
        <PlanContent turn={turn} theme={theme} />
      </div>
    </Drawer>
  );
}
