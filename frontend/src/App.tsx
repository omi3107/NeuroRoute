import { useEffect, useState } from "react";
import { BenchmarksPage } from "./benchmarks/BenchmarksPage";
import { useChat } from "./chat/useChat";
import { APPS } from "./lib/config";
import { loadBudget, saveBudget, type Budget } from "./chat/settings";
import { ChatPanel } from "./shell/ChatPanel";
import { LeftNav } from "./shell/LeftNav";
import { RightPanel } from "./shell/RightPanel";

/** Three-panel shell: nav | chat | live view (SPEC-08). */
type Page = "chat" | "benchmarks";
const pageFromHash = (): Page => (globalThis.location?.hash === "#/benchmarks" ? "benchmarks" : "chat");

export function App() {
  const [page, setPageState] = useState<Page>(pageFromHash);
  useEffect(() => {
    const on = () => setPageState(pageFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const setPage = (p: Page) => {
    window.location.hash = p === "benchmarks" ? "#/benchmarks" : "";
    setNavOpen(false);
  };
  const chat = useChat();
  const [appId, setAppId] = useState<string>(APPS[0].id);
  const [navOpen, setNavOpen] = useState(false);
  const [budget, setBudget] = useState<Budget>(() => loadBudget(globalThis.localStorage));
  const last = chat.state.order[chat.state.order.length - 1];

  return (
    <div className="flex h-full overflow-hidden">
      {navOpen && (
        <div className="fixed inset-0 z-20 bg-black/50 md:hidden" onClick={() => setNavOpen(false)} aria-hidden />
      )}
      <LeftNav
        appId={appId}
        onApp={(id) => {
          setAppId(id);
          setNavOpen(false);
        }}
        onNewChat={() => {
          chat.clear();
          setNavOpen(false);
        }}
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
      />
      {page === "benchmarks" ? (
        <BenchmarksPage onMenu={() => setNavOpen(true)} />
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
        onMenu={() => setNavOpen(true)}
      />
      <RightPanel turn={last ? chat.state.turns[last] : undefined} />
      </>
      )}
    </div>
  );
}
