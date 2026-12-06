import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import type { ChatState, Turn } from "../chat/reducer";
import { stageLabel } from "../chat/selectors";
import { APPS } from "../lib/config";
import { budgetLabel, promptsFor, type Budget } from "../chat/settings";
import { cn } from "../lib/cn";
import { Button } from "../ui/button";
import { VoiceInput } from "../voice/VoiceInput";
import { ConfidenceBadge, ThoughtStrip } from "./ThoughtStrip";

type Props = {
  state: ChatState;
  appId: string;
  budget: Budget;
  busy: boolean;
  onSend: (text: string) => boolean;
  onRetry: (id: string) => void;
  onStop: () => void;
  onMenu: () => void;
};

const LEVEL_DOT = { easy: "bg-ok", medium: "bg-warn", "high-risk": "bg-bad" };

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
        <ThoughtStrip t={t} />
      </div>
    );
  }
  if (t.status !== "done") {
    return (
      <div className="rounded-xl border border-line bg-card p-4 text-sm text-muted" aria-live="polite">
        <div className="flex items-start gap-3">
          <span className="mt-1 h-2 w-2 shrink-0 animate-ping rounded-full bg-accent" />
          <span className={cn(t.status === "waking" && "text-warn")}>{stageLabel(t)}</span>
        </div>
        <ThoughtStrip t={t} />
      </div>
    );
  }
  return (
    <div className={cn("rounded-xl border bg-card p-4", t.lowConfidence ? "border-bad/40" : "border-line")}>
      {t.lowConfidence && (
        <div role="note" className="mb-3 flex items-start gap-2 rounded-lg bg-bad/10 px-3 py-2 text-sm text-red-300">
          <span aria-hidden>⚠</span>
          <span>Low confidence: NeuroRoute could not verify this answer. Double-check it before you rely on it.</span>
        </div>
      )}
      {t.answer ? (
        <div className="whitespace-pre-wrap break-words leading-relaxed">{t.answer}</div>
      ) : (
        <div className="italic text-muted">The model returned an empty answer.</div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <ConfidenceBadge score={t.confidence ?? 0} low={t.lowConfidence} note={t.final?.confidence_note} />
      </div>
      <ThoughtStrip t={t} />
    </div>
  );
}

export function ChatPanel({ state, appId, budget, busy, onSend, onRetry, onStop, onMenu }: Props) {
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
                {promptsFor(appId).map((p) => (
                  <button
                    key={p.text}
                    type="button"
                    onClick={() => setText(p.text)}
                    title={`${p.level} example`}
                    className="flex max-w-full items-center gap-2 rounded-full border border-line px-3 py-1.5 text-left text-sm text-muted hover:border-accent/50 hover:text-fg"
                  >
                    <span className={cn("h-2 w-2 shrink-0 rounded-full", LEVEL_DOT[p.level])} aria-hidden />
                    <span className="sr-only">{p.level}:</span>
                    <span className="truncate">{p.text}</span>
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
        <div className="mx-auto mt-1 max-w-3xl px-2 text-[11px] text-muted">
          {appName} · {budgetLabel(budget)}
        </div>
      </div>
    </section>
  );
}
