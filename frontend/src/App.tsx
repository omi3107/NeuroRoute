import { useState } from "react";
import { useChat } from "./chat/useChat";
import { APPS } from "./lib/config";
import { ChatPanel } from "./shell/ChatPanel";
import { LeftNav } from "./shell/LeftNav";
import { RightPanel } from "./shell/RightPanel";

/** Three-panel shell: nav | chat | live view (SPEC-08). */
export function App() {
  const chat = useChat();
  const [appId, setAppId] = useState<string>(APPS[0].id);
  const [navOpen, setNavOpen] = useState(false);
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
      />
      <ChatPanel
        state={chat.state}
        appId={appId}
        busy={chat.busy}
        onSend={(text) => chat.send(appId, text)}
        onRetry={chat.retry}
        onStop={chat.stop}
        onMenu={() => setNavOpen(true)}
      />
      <RightPanel turn={last ? chat.state.turns[last] : undefined} />
    </div>
  );
}
