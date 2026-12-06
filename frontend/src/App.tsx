import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { useEffect, useState } from "react";
import { BenchmarksPage } from "./benchmarks/BenchmarksPage";
import { lastTurnId, remove, upsert, type History } from "./chat/history";
import { loadBudget, saveBudget, type Budget } from "./chat/settings";
import { useChat } from "./chat/useChat";
import { APPS } from "./lib/config";
import { ChatPanel } from "./shell/ChatPanel";
import { LeftNav } from "./shell/LeftNav";
import { RightPanel } from "./shell/RightPanel";

type Page = "chat" | "benchmarks";
const pageFromHash = (): Page => (globalThis.location?.hash === "#/benchmarks" ? "benchmarks" : "chat");

let chatSeq = 0;
const newChatId = () => `c${Date.now().toString(36)}${(chatSeq++).toString(36)}`;

/** Three-panel shell: nav | chat | live view (SPEC-08). */
export function App() {
  const [page, setPageState] = useState<Page>(pageFromHash);
  useEffect(() => {
    const on = () => setPageState(pageFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const chat = useChat();
  const [appId, setAppId] = useState<string>(APPS[0].id);
  const [navOpen, setNavOpen] = useState(false); // mobile slide-in
  const [collapsed, setCollapsed] = useState(false); // desktop hide
  const [budget, setBudget] = useState<Budget>(() => loadBudget(globalThis.localStorage));
  const [history, setHistory] = useState<History>([]);
  const [chatId, setChatId] = useState(newChatId);

  // Keep the current chat saved in history (skipped while a run is streaming).
  const first = chat.state.order[0];
  const chatApp = first ? chat.state.turns[first].appId : appId;
  useEffect(() => {
    setHistory((h) => upsert(h, chatId, chatApp, chat.state));
  }, [chat.state, chatId, chatApp]);

  const setPage = (p: Page) => {
    window.location.hash = p === "benchmarks" ? "#/benchmarks" : "";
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
    setHistory((h) => remove(h, id));
    if (id === chatId) newChat();
  };

  const last = lastTurnId(chat.state);

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-full overflow-hidden">
        {navOpen && <div className="fixed inset-0 z-20 bg-black/50 md:hidden" onClick={() => setNavOpen(false)} aria-hidden />}
        <LeftNav
          appId={appId}
          onApp={(id) => {
            setAppId(id);
            setNavOpen(false);
          }}
          onNewChat={newChat}
          busy={chat.busy}
          open={navOpen}
          onClose={() => setNavOpen(false)}
          page={page}
          onPage={setPage}
          budget={budget}
          onBudget={(b) => {
            setBudget(b);
            saveBudget(globalThis.localStorage, b);
          }}
          history={history}
          chatId={chatId}
          onOpenChat={openChat}
          onDeleteChat={deleteChat}
          collapsed={collapsed}
          onCollapse={() => setCollapsed(true)}
        />
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={page === "chat" ? `chat-${chatId}` : "benchmarks"}
            className="flex min-w-0 flex-1"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
          >
            {page === "benchmarks" ? (
              <BenchmarksPage onMenu={openMenu} navCollapsed={collapsed} />
            ) : (
              <>
                <ChatPanel
                  state={chat.state}
                  appId={appId}
                  budget={budget}
                  busy={chat.busy}
                  onSend={(text, file) => chat.send(appId, text, budget, file)}
                  onRetry={chat.retry}
                  onStop={chat.stop}
                  onMenu={openMenu}
                  navCollapsed={collapsed}
                />
                <RightPanel turn={last ? chat.state.turns[last] : undefined} />
              </>
            )}
          </motion.div>
        </AnimatePresence>
      </div>
    </MotionConfig>
  );
}
