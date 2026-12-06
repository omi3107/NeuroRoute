import { useEffect, useState } from "react";
import { APPS, apiUrl, mockEnabled } from "../lib/config";
import { cn } from "../lib/cn";
import { Button } from "../ui/button";
import type { Budget } from "../chat/settings";
import type { History } from "../chat/history";
import { AnimatePresence, motion } from "motion/react";
import { BudgetSettings } from "./BudgetSettings";

type Props = {
  appId: string;
  onApp: (id: string) => void;
  onNewChat: () => void;
  busy: boolean;
  open: boolean;
  onClose: () => void;
  budget: Budget;
  page: "chat" | "benchmarks";
  onPage: (p: "chat" | "benchmarks") => void;
  onBudget: (b: Budget) => void;
  history: History;
  chatId: string;
  onOpenChat: (id: string) => void;
  onDeleteChat: (id: string) => void;
  collapsed: boolean;
  onCollapse: () => void;
};

type Health = "checking" | "ok" | "degraded" | "down" | "mock";

function useHealth(): Health {
  const [h, setH] = useState<Health>(mockEnabled() ? "mock" : "checking");
  useEffect(() => {
    if (mockEnabled()) return;
    const ctrl = new AbortController();
    fetch(`${apiUrl()}/health`, { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((b: { db?: string }) => setH(b.db === "ok" ? "ok" : "degraded"))
      .catch(() => !ctrl.signal.aborted && setH("down"));
    return () => ctrl.abort();
  }, []);
  return h;
}

const HEALTH: Record<Health, [string, string]> = {
  checking: ["bg-warn animate-pulse", "Checking backend… (may be waking up)"],
  ok: ["bg-ok", "Backend online"],
  degraded: ["bg-warn", "Backend online (DB degraded)"],
  down: ["bg-bad", "Backend asleep or unreachable"],
  mock: ["bg-accent", "Mock mode (fake events)"],
};

export function LeftNav({ appId, onApp, onNewChat, busy, open, onClose, budget, onBudget, page, onPage, history, chatId, onOpenChat, onDeleteChat, collapsed, onCollapse }: Props) {
  const health = useHealth();
  return (
    <aside
      className={cn(
        "flex w-64 shrink-0 flex-col overflow-hidden border-r border-line bg-panel",
        "fixed inset-y-0 left-0 z-30 transition-[transform,width,border-color] duration-300 ease-out md:static md:translate-x-0",
        open ? "translate-x-0" : "-translate-x-full",
        collapsed && "md:w-0 md:border-transparent",
      )}
      aria-label="Navigation"
    >
      <div className="flex items-center justify-between px-4 py-4">
        <div className="flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-lg bg-accent font-bold text-white">N</div>
          <div>
            <div className="font-semibold leading-tight">NeuroRoute</div>
            <div className="text-xs text-muted">Self-optimizing AI gateway</div>
          </div>
        </div>
        <Button variant="ghost" size="icon" className="hidden md:inline-flex" onClick={onCollapse} aria-label="Hide sidebar" title="Hide sidebar">
          «
        </Button>
        <Button variant="ghost" size="icon" className="md:hidden" onClick={onClose} aria-label="Close menu">
          ✕
        </Button>
      </div>

      <div className="px-3">
        <Button variant="outline" className="w-full justify-start" onClick={() => {
            onNewChat();
            onPage("chat");
          }} disabled={busy}>
          ＋ New chat
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
      <nav className="mt-6 px-3">
        <div className="px-2 pb-2 text-xs font-medium uppercase tracking-wide text-muted">Apps</div>
        <ul className="space-y-1">
          {APPS.map((a) => (
            <li key={a.id}>
              <button
                type="button"
                onClick={() => {
                  onApp(a.id);
                  onPage("chat");
                }}
                disabled={busy}
                aria-pressed={a.id === appId}
                className={cn(
                  "w-full rounded-lg px-3 py-2 text-left transition-colors disabled:opacity-60",
                  a.id === appId ? "bg-accent/15 text-fg ring-1 ring-accent/40" : "hover:bg-white/5",
                )}
              >
                <div className="text-sm font-medium">{a.name}</div>
                <div className="text-xs text-muted">{a.blurb}</div>
              </button>
            </li>
          ))}
        </ul>
      </nav>

      {history.length > 0 && (
        <div className="mt-6 px-3">
          <div className="px-2 pb-2 text-xs font-medium uppercase tracking-wide text-muted">History</div>
          <ul className="space-y-0.5">
            <AnimatePresence initial={false}>
              {history.map((c) => (
                <motion.li
                  key={c.id}
                  layout
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, height: 0 }}
                  className="group flex items-center"
                >
                  <button
                    type="button"
                    onClick={() => onOpenChat(c.id)}
                    disabled={busy}
                    aria-current={c.id === chatId ? "true" : undefined}
                    title={c.title}
                    className={cn(
                      "min-w-0 flex-1 truncate rounded-lg px-3 py-1.5 text-left text-sm disabled:opacity-60",
                      c.id === chatId && page === "chat" ? "bg-white/10 text-fg" : "text-muted hover:bg-white/5 hover:text-fg",
                    )}
                  >
                    {c.title}
                  </button>
                  <button
                    type="button"
                    onClick={() => onDeleteChat(c.id)}
                    disabled={busy}
                    aria-label={`Delete chat: ${c.title}`}
                    className="px-2 text-xs text-muted opacity-0 hover:text-bad focus:opacity-100 group-hover:opacity-100 disabled:hidden"
                  >
                    ✕
                  </button>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        </div>
      )}

      <div className="mt-6 px-3 pb-4">
        <div className="px-2 pb-2 text-xs font-medium uppercase tracking-wide text-muted">More</div>
        <button
          type="button"
          onClick={() => onPage(page === "benchmarks" ? "chat" : "benchmarks")}
          aria-pressed={page === "benchmarks"}
          className={cn("w-full rounded-lg px-3 py-2 text-left text-sm", page === "benchmarks" ? "bg-accent/15 ring-1 ring-accent/40" : "hover:bg-white/5")}
        >
          {page === "benchmarks" ? "← Back to chat" : "Benchmarks"}
        </button>
        <BudgetSettings budget={budget} onChange={onBudget} />
      </div>
      </div>

      <div className="mt-auto flex items-center gap-2 border-t border-line px-4 py-3 text-xs text-muted">
        <span className={cn("h-2 w-2 rounded-full", HEALTH[health][0])} />
        {HEALTH[health][1]}
      </div>
    </aside>
  );
}
