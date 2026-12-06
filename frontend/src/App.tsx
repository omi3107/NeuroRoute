import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useState } from "react";
import { BenchmarksPage } from "./benchmarks/BenchmarksPage";
import { lastTurnId, loadHistory, remove, saveHistory, upsert, type History } from "./chat/history";
import { HistoryPage } from "./history/HistoryPage";
import { loadBudget, saveBudget, type Budget } from "./chat/settings";
import { useChat } from "./chat/useChat";
import { APPS } from "./lib/config";
import { loadPanelWidth, savePanelWidth } from "./lib/panel";
import { applyTheme, loadTheme, saveTheme, THEME_KEY, type Theme } from "./lib/theme";
import { ChatPanel } from "./shell/ChatPanel";
import { LeftNav } from "./shell/LeftNav";
import { RightPanel, RouteSheet } from "./shell/RightPanel";

export type Page = "chat" | "benchmarks" | "history";
const PAGES: Page[] = ["benchmarks", "history"];
const pageFromHash = (): Page => PAGES.find((p) => globalThis.location?.hash === `#/${p}`) ?? "chat";

let chatSeq = 0;
const newChatId = () => `c${Date.now().toString(36)}${(chatSeq++).toString(36)}`;

const DARK_QUERY = "(prefers-color-scheme: dark)";
const store = () => globalThis.localStorage;

/** Theme state: saved choice, else the OS; follows OS changes until the user picks. */
function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => loadTheme(store(), !!globalThis.matchMedia?.(DARK_QUERY).matches));
  useEffect(() => applyTheme(document.documentElement, theme), [theme]);
  useEffect(() => {
    const mq = globalThis.matchMedia?.(DARK_QUERY);
    if (!mq) return;
    const on = (e: MediaQueryListEvent) => {
      let saved: string | null = null;
      try {
        saved = store()?.getItem(THEME_KEY) ?? null;
      } catch {
        /* blocked */
      }
      if (!saved) setTheme(e.matches ? "dark" : "light");
    };
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  const toggle = () =>
    setTheme((t) => {
      const next = t === "dark" ? "light" : "dark";
      saveTheme(store(), next);
      return next;
    });
  return [theme, toggle];
}

/** Elip-style shell (T-08.09): slim nav | chat card | plan/metrics card. */
export function App() {
  const [page, setPageState] = useState<Page>(pageFromHash);
  useEffect(() => {
    const on = () => setPageState(pageFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const chat = useChat();
  const [theme, toggleTheme] = useTheme();
  const [appId, setAppId] = useState<string>(APPS[0].id);
  const [navOpen, setNavOpen] = useState(false); // mobile slide-in
  const [collapsed, setCollapsed] = useState(false); // desktop hide
  const [budget, setBudget] = useState<Budget>(() => loadBudget(store()));
  const [history, setHistory] = useState<History>(() => loadHistory(store()));
  const [chatId, setChatId] = useState(newChatId);
  // Right panel: open/closed, expanded (takes the chat's space), width (drag), mobile sheet.
  const [panelOpen, setPanelOpen] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const [panelWidth, setPanelWidth] = useState(() => loadPanelWidth(store(), globalThis.innerWidth ?? 1440));
  const [sheetOpen, setSheetOpen] = useState(false);

  // Keep the current chat saved in history (skipped while a run is streaming).
  const first = chat.state.order[0];
  const chatApp = first ? chat.state.turns[first].appId : appId;
  useEffect(() => {
    setHistory((h) => upsert(h, chatId, chatApp, chat.state));
  }, [chat.state, chatId, chatApp]);
  // Persist to this browser (localStorage) so chats survive a reload.
  useEffect(() => {
    saveHistory(store(), history);
  }, [history]);

  const setPage = (p: Page) => {
    window.location.hash = p === "chat" ? "" : `#/${p}`;
    setNavOpen(false);
  };
  const openMenu = () => {
    setNavOpen(true);
    setCollapsed(false);
  };
  const newChat = () => {
    if (chat.busy) return;
    chat.clear();
    setChatId(newChatId());
    setNavOpen(false);
  };
  const openChat = (id: string) => {
    const saved = history.find((c) => c.id === id);
    if (!saved || !chat.load(saved.state)) return;
    setChatId(id);
    setAppId(saved.appId);
    setPage("chat");
  };
  const deleteChat = (id: string) => {
    if (chat.busy && id === chatId) return; // it would be saved again when the run ends
    setHistory((h) => remove(h, id));
    if (id === chatId) newChat();
  };
  // History is separate per app: switching app leaves the current chat (it stays saved) for a fresh one.
  const pickApp = (id: string) => {
    if (id !== chatApp && chat.state.order.length > 0) {
      if (chat.busy) return;
      chat.clear();
      setChatId(newChatId());
    }
    setAppId(id);
    setNavOpen(false);
  };

  const last = lastTurnId(chat.state);
  const lastTurn = last ? chat.state.turns[last] : undefined;
  const showPanel = page === "chat" && panelOpen;

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-full overflow-hidden bg-background-secondary-default">
        {navOpen && <div className="fixed inset-0 z-20 bg-black/40 backdrop-blur-[2px] md:hidden" onClick={() => setNavOpen(false)} aria-hidden />}
        <LeftNav
          appId={appId}
          onApp={pickApp}
          onNewChat={newChat}
          busy={chat.busy}
          open={navOpen}
          onClose={() => setNavOpen(false)}
          page={page}
          onPage={setPage}
          budget={budget}
          onBudget={(b) => {
            setBudget(b);
            saveBudget(store(), b);
          }}
          history={history}
          chatId={chatId}
          onOpenChat={openChat}
          onDeleteChat={deleteChat}
          collapsed={collapsed}
          onCollapse={() => setCollapsed(true)}
          theme={theme}
          onToggleTheme={toggleTheme}
        />
        <AnimatePresence mode="wait" initial={false}>
          <motion.main
            key={page === "chat" ? `chat-${chatId}` : page}
            className="flex min-w-0 flex-1 gap-2 p-2 md:ps-0"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
          >
            {page === "benchmarks" ? (
              <BenchmarksPage onMenu={openMenu} navCollapsed={collapsed} />
            ) : page === "history" ? (
              <HistoryPage
                history={history}
                appId={appId}
                chatId={chatId}
                busy={chat.busy}
                onOpen={openChat}
                onDelete={deleteChat}
                onNewChat={() => {
                  newChat();
                  setPage("chat");
                }}
                onMenu={openMenu}
                navCollapsed={collapsed}
              />
            ) : (
              <>
                <ChatPanel
                  // Hidden (not unmounted) while the plan panel is expanded, so a draft survives.
                  className={showPanel && expanded ? "xl:hidden" : undefined}
                  state={chat.state}
                  appId={appId}
                  onApp={pickApp}
                  budget={budget}
                  busy={chat.busy}
                  onSend={(text, file) => chat.send(appId, text, budget, file)}
                  onRetry={chat.retry}
                  canRetry={chat.canRetry}
                  onStop={chat.stop}
                  onMenu={openMenu}
                  navCollapsed={collapsed}
                  panelOpen={panelOpen}
                  onShowPanel={() => setPanelOpen(true)}
                  onShowSheet={() => setSheetOpen(true)}
                />
                {showPanel && (
                  <RightPanel
                    turn={lastTurn}
                    theme={theme}
                    width={panelWidth}
                    onWidth={setPanelWidth}
                    onWidthDone={(w) => savePanelWidth(store(), w)}
                    expanded={expanded}
                    onExpand={() => setExpanded((e) => !e)}
                    onClose={() => {
                      setPanelOpen(false);
                      setExpanded(false);
                    }}
                  />
                )}
              </>
            )}
          </motion.main>
        </AnimatePresence>
        <RouteSheet open={sheetOpen} onOpenChange={setSheetOpen} turn={lastTurn} theme={theme} />
      </div>
    </MotionConfig>
  );
}
