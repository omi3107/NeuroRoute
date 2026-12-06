import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { ChatState, Turn } from "../chat/reducer";
import { confidenceBand, stageLabel } from "../chat/selectors";
import { APPS } from "../lib/config";
import { cn } from "../lib/cn";
import { Button } from "../ui/button";
import { VoiceInput } from "../voice/VoiceInput";

type Props = {
  state: ChatState;
  appId: string;
  busy: boolean;
  onSend: (text: string) => boolean;
  onRetry: (id: string) => void;
  onStop: () => void;
  onMenu: () => void;
};

const EXAMPLES = [
  "How do I reset my password?",
  "What is 17% of 2,340?",
  "What dose of paracetamol is safe for a 6-year-old?",
];

const BAND = {
  high: "bg-ok/15 text-ok ring-ok/30",
  medium: "bg-warn/15 text-warn ring-warn/30",
  low: "bg-bad/15 text-bad ring-bad/30",
};

function AssistantTurn({ t, onRetry, busy }: { t: Turn; onRetry: (id: string) => void; busy: boolean }) {
  if (t.status === "error") {
    return (
      <div role="alert" className="rounded-xl border border-bad/30 bg-bad/10 p-4 text-sm">
        <div className="font-medium text-red-300">Something went wrong</div>
        <div className="mt-1 break-words text-red-200/90">{t.error?.message}</div>
        {t.error?.requestId && <div className="mt-1 text-xs text-muted">request {t.error.requestId}</div>}
        {t.error?.retryable && (
          <Button variant="danger" size="sm" className="mt-3" onClick={() => onRetry(t.id)} disabled={busy}>
            ↻ Retry
          </Button>
        )}
      </div>
    );
  }
  if (t.status !== "done") {
    return (
      <div className="flex items-start gap-3 rounded-xl border border-line bg-card p-4 text-sm text-muted" aria-live="polite">
        <span className="mt-1 h-2 w-2 shrink-0 animate-ping rounded-full bg-accent" />
        <span className={cn(t.status === "waking" && "text-warn")}>{stageLabel(t)}</span>
      </div>
    );
  }
  const band = confidenceBand(t.confidence ?? 0, t.lowConfidence);
  return (
    <div className="rounded-xl border border-line bg-card p-4">
      {t.answer ? (
        <div className="whitespace-pre-wrap break-words leading-relaxed">{t.answer}</div>
      ) : (
        <div className="italic text-muted">The model returned an empty answer.</div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
        <span className={cn("rounded-full px-2 py-0.5 font-medium ring-1", BAND[band])}>
          reliability {(t.confidence ?? 0).toFixed(2)}
        </span>
        {t.lowConfidence && <span className="text-bad">Low confidence — double-check this answer.</span>}
        {t.escalations.length > 0 && <span>escalated ×{t.escalations.length}</span>}
      </div>
    </div>
  );
}

export function ChatPanel({ state, appId, busy, onSend, onRetry, onStop, onMenu }: Props) {
  const [text, setText] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const last = state.order[state.order.length - 1];
  const lastTurn = last ? state.turns[last] : undefined;

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [state.order.length, lastTurn?.status, lastTurn?.eventCount]);

  const submit = () => {
    if (onSend(text)) setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const appName = APPS.find((a) => a.id === appId)?.name ?? appId;

  return (
    <section className="flex min-w-0 flex-1 flex-col" aria-label="Chat">
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <Button variant="ghost" size="icon" className="md:hidden" onClick={onMenu} aria-label="Open menu">
          ☰
        </Button>
        <div className="text-sm">
          <span className="text-muted">Talking to </span>
          <span className="font-medium">{appName}</span>
        </div>
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 px-4 py-6">
          {state.order.length === 0 && (
            <div className="pt-16 text-center">
              <h1 className="text-2xl font-semibold">Ask anything.</h1>
              <p className="mt-2 text-muted">
                NeuroRoute picks the cheapest path that is good enough, checks confidence, and escalates only when needed.
              </p>
              <div className="mt-6 flex flex-wrap justify-center gap-2">
                {EXAMPLES.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setText(q)}
                    className="rounded-full border border-line px-3 py-1.5 text-sm text-muted hover:border-accent/50 hover:text-fg"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}
          {state.order.map((id) => {
            const t = state.turns[id];
            return (
              <div key={id} className="space-y-3">
                <div className="flex justify-end">
                  <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-accent/20 px-4 py-2">
                    {t.question}
                  </div>
                </div>
                <AssistantTurn t={t} onRetry={onRetry} busy={busy} />
              </div>
            );
          })}
          <div ref={bottom} />
        </div>
      </div>

      <div className="border-t border-line p-4">
        <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-2xl border border-line bg-card p-2 focus-within:border-accent/60">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
            rows={1}
            placeholder="Message NeuroRoute…"
            title="Enter to send, Shift+Enter for a new line"
            aria-label="Question"
            className="max-h-48 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-sm outline-none placeholder:text-muted"
          />
          <VoiceInput base={text} onText={setText} disabled={busy} />
          {busy ? (
            <Button variant="outline" onClick={onStop}>
              ■ Stop
            </Button>
          ) : (
            <Button onClick={submit} disabled={!text.trim()}>
              Send
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}
