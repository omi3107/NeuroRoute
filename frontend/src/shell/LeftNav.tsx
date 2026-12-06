import {
  RiAddLine,
  RiBarChartBoxLine,
  RiChat3Line,
  RiCloseLine,
  RiHistoryLine,
  RiMoonLine,
  RiSideBarLine,
  RiSunLine,
} from "@remixicon/react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState, type ComponentType, type ReactNode } from "react";
import { Avatar } from "@/components/base/avatar/avatar";
import { Button } from "@/components/base/buttons/button";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import { forApp, type History } from "../chat/history";
import type { Budget } from "../chat/settings";
import { APPS, apiUrl, mockEnabled } from "../lib/config";
import type { Theme } from "../lib/theme";
import { BudgetSettings } from "./BudgetSettings";
import { Logo } from "./Logo";

type Props = {
  appId: string;
  onApp: (id: string) => void;
  onNewChat: () => void;
  busy: boolean;
  open: boolean;
  onClose: () => void;
  budget: Budget;
  page: Page;
  onPage: (p: Page) => void;
  onBudget: (b: Budget) => void;
  history: History;
  chatId: string;
  onOpenChat: (id: string) => void;
  onDeleteChat: (id: string) => void;
  collapsed: boolean;
  onCollapse: () => void;
  theme: Theme;
  onToggleTheme: () => void;
};

type Page = "chat" | "benchmarks" | "history";
const RECENT = 5; // sidebar shows the app's newest few; the History page has them all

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

// [dot class, title, detail]
const HEALTH: Record<Health, [string, string, string]> = {
  checking: ["bg-yellow-500 animate-pulse", "Checking backend", "It may be waking up"],
  ok: ["bg-green-500", "Backend online", "All systems normal"],
  degraded: ["bg-yellow-500", "Backend online", "Database degraded"],
  down: ["bg-red-500", "Backend offline", "Asleep or unreachable"],
  mock: ["bg-indigo-500", "Mock mode", "Fake events, no model calls"],
};

const APP_TINT = ["blue", "pink", "lime"] as const;
// Text + dot colour matching each app's avatar tint (Recent chats label).
const TINT_TEXT: Record<(typeof APP_TINT)[number], [string, string]> = {
  blue: ["text-blue-600 dark:text-blue-400", "bg-blue-500"],
  pink: ["text-pink-600 dark:text-pink-400", "bg-pink-500"],
  lime: ["text-lime-700 dark:text-lime-400", "bg-lime-500"],
};

function SectionLabel({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("px-2.5 pb-1 text-caption-1-medium", className ?? "text-text-secondary")}>{children}</div>;
}

function NavRow({
  icon: Icon,
  label,
  active,
  onClick,
}: {
  icon: ComponentType<{ className?: string }>;
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={cx(
        "flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-start text-body-medium outline-none transition-colors",
        "focus-visible:ring-2 focus-visible:ring-border-focus-ring",
        active
          ? "bg-background-primary-default text-text-primary shadow-xs"
          : "text-text-secondary hover:bg-background-secondary-hover hover:text-text-primary",
      )}
    >
      <Icon className="size-5 shrink-0" />
      {label}
    </button>
  );
}

export function LeftNav(p: Props) {
  const health = useHealth();
  const [dot, title, detail] = HEALTH[health];
  const recent = forApp(p.history, p.appId);
  const appIdx = Math.max(0, APPS.findIndex((a) => a.id === p.appId));
  const [tintText, tintDot] = TINT_TEXT[APP_TINT[appIdx % APP_TINT.length]];
  const appName = APPS[appIdx].name;
  return (
    <aside
      className={cx(
        "flex w-64 shrink-0 flex-col overflow-hidden bg-background-secondary-default",
        "fixed inset-y-0 start-0 z-30 transition-[transform,width] duration-300 ease-out md:static md:translate-x-0",
        p.open ? "translate-x-0 shadow-xl md:shadow-none" : "-translate-x-full",
        p.collapsed && "md:w-0",
      )}
      aria-label="Navigation"
    >
      <div className="flex w-64 items-center justify-between px-4 pb-3 pt-4">
        <div className="flex items-center gap-2.5">
          <Logo />
          <div className="text-headline-semibold text-text-primary">NeuroRoute</div>
        </div>
        <TooltipTrigger>
          <IconButton icon={RiSideBarLine} size="small" className="hidden md:inline-flex" onClick={p.onCollapse} aria-label="Hide sidebar" />
          <Tooltip placement="bottom">Hide sidebar</Tooltip>
        </TooltipTrigger>
        <IconButton icon={RiCloseLine} size="small" className="md:hidden" onClick={p.onClose} aria-label="Close menu" />
      </div>

      <div className="w-64 px-3">
        <Button
          variant="secondary"
          leadingIcon={RiAddLine}
          className="w-full justify-start"
          disabled={p.busy}
          onClick={() => {
            p.onNewChat();
            p.onPage("chat");
          }}
        >
          New chat
        </Button>
      </div>

      <div className="min-h-0 w-64 flex-1 overflow-y-auto px-3 pb-3">
        <nav className="mt-4 space-y-0.5" aria-label="Pages">
          <NavRow icon={RiChat3Line} label="Chat" active={p.page === "chat"} onClick={() => p.onPage("chat")} />
          <NavRow icon={RiHistoryLine} label="History" active={p.page === "history"} onClick={() => p.onPage("history")} />
          <NavRow icon={RiBarChartBoxLine} label="Benchmarks" active={p.page === "benchmarks"} onClick={() => p.onPage("benchmarks")} />
          <BudgetSettings budget={p.budget} onChange={p.onBudget} />
        </nav>

        <div className="mt-5">
          <SectionLabel>Apps</SectionLabel>
          <ul className="space-y-0.5">
            {APPS.map((a, i) => {
              const on = a.id === p.appId;
              return (
                <li key={a.id}>
                  <button
                    type="button"
                    onClick={() => {
                      p.onApp(a.id);
                      p.onPage("chat");
                    }}
                    disabled={p.busy}
                    aria-pressed={on}
                    className={cx(
                      "flex w-full items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-start outline-none transition-colors disabled:opacity-60",
                      "focus-visible:ring-2 focus-visible:ring-border-focus-ring",
                      on ? "bg-background-primary-default shadow-xs" : "hover:bg-background-secondary-hover",
                    )}
                  >
                    <Avatar size="sm" color={APP_TINT[i % APP_TINT.length]} initials={a.name.slice(0, 1)} />
                    <span className="min-w-0">
                      <span className="block truncate text-body-medium text-text-primary">{a.name}</span>
                      <span className="block truncate text-caption-1-regular text-text-secondary">{a.blurb}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        {recent.length > 0 && (
          <div className="mt-5">
            <SectionLabel className={cx("flex items-center gap-1.5", tintText)}>
              <span className={cx("size-1.5 rounded-full", tintDot)} aria-hidden />
              Recent chats · {appName}
            </SectionLabel>
            <ul className="space-y-0.5">
              <AnimatePresence initial={false}>
                {recent.slice(0, RECENT).map((c) => {
                  const on = c.id === p.chatId && p.page === "chat";
                  return (
                    <motion.li
                      key={c.id}
                      layout
                      initial={{ opacity: 0, x: -8 }}
                      animate={{ opacity: 1, x: 0 }}
                      exit={{ opacity: 0, height: 0 }}
                      className={cx("group flex items-center rounded-xl", on ? "bg-background-primary-default shadow-xs" : "hover:bg-background-secondary-hover")}
                    >
                      <button
                        type="button"
                        onClick={() => p.onOpenChat(c.id)}
                        disabled={p.busy}
                        aria-current={c.id === p.chatId ? "true" : undefined}
                        title={c.title}
                        className={cx(
                          "min-w-0 flex-1 truncate rounded-xl px-2.5 py-1.5 text-start text-body-regular outline-none disabled:opacity-60",
                          "focus-visible:ring-2 focus-visible:ring-border-focus-ring",
                          on ? "text-text-primary" : "text-text-secondary group-hover:text-text-primary",
                        )}
                      >
                        {c.title}
                      </button>
                      <button
                        type="button"
                        onClick={() => p.onDeleteChat(c.id)}
                        disabled={p.busy}
                        aria-label={`Delete chat: ${c.title}`}
                        className="me-1 grid size-6 place-items-center rounded-md text-foreground-icon-secondary opacity-0 outline-none hover:bg-background-tertiary-default hover:text-text-error-primary focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-border-focus-ring group-hover:opacity-100 disabled:hidden"
                      >
                        <RiCloseLine className="size-4" />
                      </button>
                    </motion.li>
                  );
                })}
              </AnimatePresence>
            </ul>
            {recent.length > RECENT && (
              <button
                type="button"
                onClick={() => p.onPage("history")}
                className="mt-0.5 w-full rounded-xl px-2.5 py-1.5 text-start text-caption-1-medium text-text-secondary outline-none hover:bg-background-secondary-hover hover:text-text-primary focus-visible:ring-2 focus-visible:ring-border-focus-ring"
              >
                View all {recent.length}
              </button>
            )}
          </div>
        )}
      </div>

      {/* Footer card: backend health (where Elip has the user card) + theme switch. */}
      <div className="w-64 p-3 pt-0">
        <div className="flex items-center gap-2.5 rounded-2xl border border-border-button-default bg-background-primary-default p-2.5 shadow-xs">
          <span className="grid size-8 shrink-0 place-items-center rounded-full bg-background-secondary-default" aria-hidden>
            <span className={cx("size-2 rounded-full", dot)} />
          </span>
          <div className="min-w-0 flex-1" role="status">
            <div className="truncate text-body-medium text-text-primary">{title}</div>
            <div className="truncate text-caption-1-regular text-text-secondary">{detail}</div>
          </div>
          <TooltipTrigger>
            <IconButton
              icon={p.theme === "dark" ? RiSunLine : RiMoonLine}
              size="small"
              onClick={p.onToggleTheme}
              aria-label={p.theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            />
            <Tooltip>{p.theme === "dark" ? "Light theme" : "Dark theme"}</Tooltip>
          </TooltipTrigger>
        </div>
      </div>
    </aside>
  );
}
