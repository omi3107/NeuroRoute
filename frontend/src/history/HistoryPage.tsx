import { Cabinet } from "@lucasmarkes/hairline/react";
import { RiAddLine, RiArrowUpDoubleLine, RiChat3Line, RiCloseLine, RiMenuLine, RiSearchLine } from "@remixicon/react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Input } from "@/components/base/input/input";
import { cx } from "@/utils/cx";
import { ago, forApp, search, type History, type SavedChat } from "../chat/history";
import { APPS } from "../lib/config";
import { modelLabel } from "../lib/modelLabel";

type Props = {
  history: History;
  appId: string;
  chatId: string;
  busy: boolean;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
  onNewChat: () => void;
  onMenu: () => void;
  navCollapsed?: boolean;
};

function Row({ c, current, busy, onOpen, onDelete }: { c: SavedChat; current: boolean; busy: boolean; onOpen: () => void; onDelete: () => void }) {
  const turns = c.state.order.length;
  const last = c.state.turns[c.state.order[turns - 1]];
  const model = modelLabel(last);
  return (
    <motion.li
      layout
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, height: 0 }}
      className={cx(
        "group flex items-center rounded-2xl border bg-background-primary-default shadow-xs transition-colors",
        current ? "border-border-button-hover" : "border-border-button-default hover:border-border-button-hover",
      )}
    >
      <button
        type="button"
        onClick={onOpen}
        disabled={busy}
        aria-current={current ? "true" : undefined}
        className="flex min-w-0 flex-1 items-center gap-3 rounded-2xl p-3 text-start outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring disabled:opacity-60"
      >
        <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-background-secondary-default text-foreground-icon-secondary" aria-hidden>
          <RiChat3Line className="size-4" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-body-medium text-text-primary" title={c.title}>
            {c.title}
          </span>
          <span className="mt-0.5 flex min-w-0 items-center gap-1.5 text-caption-1-regular text-text-secondary">
            <span className="shrink-0">
              {turns} question{turns === 1 ? "" : "s"}
            </span>
            <span aria-hidden>·</span>
            <span className="min-w-0 truncate" title={model.title}>
              {model.text}
            </span>
            {model.escalated && <RiArrowUpDoubleLine className="size-3.5 shrink-0 text-yellow-600 dark:text-yellow-400" aria-label="escalated" />}
          </span>
        </span>
        <span className="shrink-0 text-caption-1-regular tabular-nums text-text-secondary">{current ? "Open now" : ago(c.updatedAt)}</span>
      </button>
      <button
        type="button"
        onClick={onDelete}
        disabled={busy}
        aria-label={`Delete chat: ${c.title}`}
        className="me-2 grid size-7 shrink-0 place-items-center rounded-md text-foreground-icon-secondary outline-none hover:bg-background-tertiary-default hover:text-text-error-primary focus-visible:ring-2 focus-visible:ring-border-focus-ring disabled:hidden md:opacity-0 md:group-hover:opacity-100 md:focus-visible:opacity-100"
      >
        <RiCloseLine className="size-4" />
      </button>
    </motion.li>
  );
}

/** Chat history page: the selected app's saved chats (this browser tab only). */
export function HistoryPage(p: Props) {
  const [query, setQuery] = useState("");
  const app = APPS.find((a) => a.id === p.appId) ?? APPS[0];
  const mine = forApp(p.history, app.id);
  const shown = search(mine, query);
  return (
    <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-3xl border border-border-button-default bg-background-secondary-default/60 shadow-xs" aria-label="History">
      <header className="flex items-center gap-2 border-b border-separator-border bg-background-primary-default px-3 py-3 sm:px-4">
        <IconButton icon={RiMenuLine} size="small" className={cx(!p.navCollapsed && "md:hidden")} onClick={p.onMenu} aria-label="Open menu" />
        <div className="min-w-0 flex-1">
          <h1 className="text-title-3-semibold text-text-primary">History</h1>
          <p className="truncate text-caption-1-regular text-text-secondary">
            {app.name} chats · kept in this browser tab only
          </p>
        </div>
        <Button variant="secondary" size="small" leadingIcon={RiAddLine} disabled={p.busy} onClick={p.onNewChat}>
          New chat
        </Button>
      </header>
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-4 p-3 sm:p-5">
          {mine.length === 0 ? (
            <div className="flex flex-col items-center pt-6 text-center">
              <div className="nr-hairline w-full max-w-64" aria-hidden>
                <Cabinet intensity={0.6} label="No saved chats" />
              </div>
              <h2 className="text-title-3-semibold text-text-primary">No {app.name} chats yet</h2>
              <p className="mt-1 max-w-sm text-body-2-regular text-text-secondary">Finished chats for this app show up here. Each app keeps its own list.</p>
            </div>
          ) : (
            <>
              <Input aria-label={`Search ${app.name} chats`} placeholder="Search chats" leadingIcon={RiSearchLine} value={query} onChange={setQuery} />
              <p className="px-1 text-caption-1-regular text-text-secondary" role="status">
                {query.trim() ? `${shown.length} of ${mine.length} chats` : `${mine.length} chat${mine.length === 1 ? "" : "s"}`}
              </p>
              {shown.length === 0 ? (
                <p className="px-1 text-body-2-regular text-text-secondary">No chats match “{query.trim()}”.</p>
              ) : (
                <ul className="space-y-2">
                  <AnimatePresence initial={false}>
                    {shown.map((c) => (
                      <Row key={c.id} c={c} current={c.id === p.chatId} busy={p.busy} onOpen={() => p.onOpen(c.id)} onDelete={() => p.onDelete(c.id)} />
                    ))}
                  </AnimatePresence>
                </ul>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
