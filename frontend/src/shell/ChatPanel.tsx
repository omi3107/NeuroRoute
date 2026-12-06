import {
  RiArrowDownSLine,
  RiArrowUpLine,
  RiAttachment2,
  RiCloseLine,
  RiCpuLine,
  RiErrorWarningLine,
  RiFileTextLine,
  RiFlowChart,
  RiImageLine,
  RiLayoutRightLine,
  RiMenuLine,
  RiMusic2Line,
  RiRefreshLine,
  RiSparkling2Line,
  RiStopFill,
} from "@remixicon/react";
import { Hub } from "@lucasmarkes/hairline/react";
import { motion } from "motion/react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { AgentThinking } from "@/components/application/agent-thinking/agent-thinking";
import { Avatar } from "@/components/base/avatar/avatar";
import { Chip } from "@/components/base/badges/chip";
import { Button } from "@/components/base/buttons/button";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Dropdown, DropdownGroup, DropdownItem, DropdownPopover, DropdownTrigger } from "@/components/base/dropdown/dropdown";
import { ScrollFade, useScrollFade } from "@/components/foundations/scroll-fade/scroll-fade";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import { ACCEPT, classify, readDataUrl, type Attachment } from "../chat/attach";
import type { ChatState, Turn } from "../chat/reducer";
import { stageLabel } from "../chat/selectors";
import { thoughtItems } from "../chat/thought";
import { budgetLabel, promptsFor, type Budget, type Level } from "../chat/settings";
import { APPS } from "../lib/config";
import { modelLabel } from "../lib/modelLabel";
import { fileKind, splitQuestion } from "../lib/question";
import { VoiceInput } from "../voice/VoiceInput";
import { Answer, SourceCards } from "./Answer";
import { Logo } from "./Logo";
import { ConfidenceBadge, ThoughtStrip } from "./ThoughtStrip";

type Props = {
  state: ChatState;
  appId: string;
  onApp: (id: string) => void;
  budget: Budget;
  busy: boolean;
  onSend: (text: string, attachment?: Attachment) => boolean;
  onRetry: (id: string) => void;
  canRetry?: (t: Turn) => boolean;
  onStop: () => void;
  onMenu: () => void;
  navCollapsed?: boolean;
  panelOpen: boolean;
  onShowPanel: () => void;
  onShowSheet: () => void;
  className?: string;
};

const LEVEL_DOT: Record<Level, string> = { easy: "bg-green-500", medium: "bg-yellow-500", "high-risk": "bg-red-500" };
const APP_TINT = ["blue", "pink", "lime"] as const;
const FILE_ICON = { image: RiImageLine, audio: RiMusic2Line, doc: RiFileTextLine };

function FileCard({ name, kind, onRemove }: { name: string; kind: "image" | "audio" | "doc"; onRemove?: () => void }) {
  const Icon = FILE_ICON[kind];
  return (
    <span className="inline-flex min-w-0 max-w-64 items-center gap-2 rounded-xl border border-border-button-default bg-background-primary-default py-1.5 ps-1.5 pe-2.5 shadow-xs">
      <span className="grid size-7 shrink-0 place-items-center rounded-lg bg-background-secondary-default text-foreground-icon-secondary">
        <Icon className="size-4" aria-hidden />
      </span>
      <span className="min-w-0">
        <span className="block truncate text-caption-1-medium text-text-primary">{name}</span>
        <span className="block text-caption-2-regular capitalize text-text-secondary">{kind === "doc" ? "Document" : kind}</span>
      </span>
      {onRemove && (
        <button type="button" onClick={onRemove} aria-label="Remove attachment" className="ms-1 grid size-5 place-items-center rounded-md text-foreground-icon-secondary outline-none hover:bg-background-secondary-default hover:text-text-primary focus-visible:ring-2 focus-visible:ring-border-focus-ring">
          <RiCloseLine className="size-4" />
        </button>
      )}
    </span>
  );
}

const MODEL_DOT = { auto: "bg-neutral-400", running: "bg-accent-500 animate-pulse motion-reduce:animate-none", done: "bg-green-500", error: "bg-red-500" };

/** Live model label beside Attach: what is answering the current request. */
function ModelChip({ turn }: { turn?: Turn }) {
  const m = modelLabel(turn);
  return (
    <TooltipTrigger>
      <button
        type="button"
        aria-label={`Model: ${m.title}`}
        aria-live="polite"
        className="flex h-8 min-w-0 max-w-[min(15rem,40vw)] items-center gap-1.5 rounded-full bg-background-secondary-default px-3 text-body-2-medium text-text-primary outline-none focus-visible:ring-2 focus-visible:ring-border-focus-ring"
      >
        <RiCpuLine className="size-4 shrink-0 text-foreground-icon-secondary" aria-hidden />
        <span className={cx("size-1.5 shrink-0 rounded-full", MODEL_DOT[m.state])} aria-hidden />
        <span className="truncate">{m.text}</span>
        {m.escalated && <span className="shrink-0 text-yellow-600 dark:text-yellow-400" aria-hidden>⚠</span>}
      </button>
      <Tooltip>{m.title}</Tooltip>
    </TooltipTrigger>
  );
}

function AssistantTurn({ t, onRetry, canRetry, busy }: { t: Turn; onRetry: (id: string) => void; canRetry?: (t: Turn) => boolean; busy: boolean }) {
  const retryOk = !canRetry || canRetry(t);
  let body;
  if (t.status === "error") {
    body = (
      <div role="alert" className="rounded-2xl border border-border-error-default/40 bg-background-tertiary-error/60 p-4">
        <div className="flex items-center gap-2 text-body-medium text-text-error-primary">
          <RiErrorWarningLine className="size-5" aria-hidden />
          Something went wrong
        </div>
        <div className="mt-1 break-words text-body-2-regular text-text-primary">{t.error?.message}</div>
        {t.error?.requestId && <div className="mt-1 text-caption-1-regular text-text-secondary">request {t.error.requestId}</div>}
        {t.error?.retryable && !retryOk && (
          <div className="mt-2 text-caption-1-regular text-text-secondary">To try again, attach the file again and send.</div>
        )}
        {t.error?.retryable && retryOk && (
          <Button variant="secondary" size="small" leadingIcon={RiRefreshLine} className="mt-3" onClick={() => onRetry(t.id)} disabled={busy}>
            Retry
          </Button>
        )}
        <ThoughtStrip t={t} />
      </div>
    );
  } else if (t.status !== "done") {
    body = (
      <div aria-live="polite">
        {/* Once steps arrive, the log's own tail row shows the live stage. */}
        {thoughtItems(t).length === 0 && (
          <AgentThinking variant="wave" tone="accent" label={t.status === "waking" ? "Waking the server" : stageLabel(t)} className="min-h-6" />
        )}
        {t.status === "waking" && (
          <p className="mt-2 rounded-xl bg-status-yellow-background px-3 py-2 text-body-2-regular text-status-yellow-text">{stageLabel(t)}</p>
        )}
        <ThoughtStrip t={t} />
      </div>
    );
  } else {
    body = (
      <div>
        {t.lowConfidence && (
          <div role="note" className="mb-3 flex items-start gap-2 rounded-xl bg-status-rose-background px-3 py-2 text-body-2-regular text-status-rose-text">
            <RiErrorWarningLine className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>Low confidence: NeuroRoute could not verify this answer. Double-check it before you rely on it.</span>
          </div>
        )}
        {t.answer ? <Answer text={t.answer} sources={t.sources} /> : <div className="italic text-text-secondary">The model returned an empty answer.</div>}
        <SourceCards sources={t.sources} />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <ConfidenceBadge score={t.confidence ?? 0} low={t.lowConfidence} note={t.final?.confidence_note} />
        </div>
        <ThoughtStrip t={t} />
      </div>
    );
  }
  return (
    <div className="flex gap-3">
      <Logo className="mt-0.5 size-7 rounded-lg" />
      <div className="min-w-0 flex-1">{body}</div>
    </div>
  );
}

export function ChatPanel({ state, appId, onApp, budget, busy, onSend, onRetry, canRetry, onStop, onMenu, navCollapsed, panelOpen, onShowPanel, onShowSheet, className }: Props) {
  const [text, setText] = useState("");
  const [file, setFile] = useState<Attachment | undefined>();
  const [fileError, setFileError] = useState<string | null>(null);
  const [voice, setVoice] = useState<{ listening: boolean; interim: string; error: string | null }>({ listening: false, interim: "", error: null });
  const fileInput = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const fade = useScrollFade();
  const pick = async (f: File | undefined) => {
    if (!f) return;
    const c = classify(f);
    if (!c.ok) return setFileError(c.error);
    try {
      setFile({ kind: c.kind, name: f.name, size: f.size, dataUrl: await readDataUrl(f) });
      setFileError(null);
    } catch {
      setFileError(`Couldn't read "${f.name}".`);
    }
  };
  const bottom = useRef<HTMLDivElement>(null);
  const last = state.order[state.order.length - 1];
  const lastTurn = last ? state.turns[last] : undefined;

  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [state.order.length, lastTurn?.status, lastTurn?.eventCount]);

  // Auto-grow the composer up to its max height.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 192)}px`;
  }, [text]);

  const submit = () => {
    if (onSend(text, file)) {
      setText("");
      setFile(undefined);
    }
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };
  const usePrompt = (p: string) => {
    setText(p);
    box.current?.focus();
    // A closing menu hands focus back to its trigger; take it into the composer after that.
    window.setTimeout(() => box.current?.focus(), 220);
  };
  const appIdx = Math.max(0, APPS.findIndex((a) => a.id === appId));
  const app = APPS[appIdx];
  const prompts = promptsFor(appId);

  return (
    <section
      className={cx("relative flex min-w-0 flex-1 flex-col overflow-hidden rounded-3xl border border-border-button-default bg-background-primary-default shadow-xs", className)}
      aria-label="Chat"
    >
      <header className="flex items-center gap-2 px-3 py-3 sm:px-4">
        <IconButton icon={RiMenuLine} size="small" className={cx(!navCollapsed && "md:hidden")} onClick={onMenu} aria-label="Open menu" />
        <Dropdown>
          <DropdownTrigger
            isDisabled={busy}
            aria-label={`App: ${app.name}. Change app`}
            className="flex items-center gap-2 rounded-full border border-border-button-default bg-background-primary-default py-1 ps-1 pe-2.5 shadow-xs transition-colors hover:bg-background-primary-hover data-[disabled]:opacity-60"
          >
            <Avatar size="sm" color={APP_TINT[appIdx % APP_TINT.length]} initials={app.name.slice(0, 1)} />
            <span className="text-body-medium text-text-primary">{app.name}</span>
            <RiArrowDownSLine className="size-4 text-foreground-icon-secondary" aria-hidden />
          </DropdownTrigger>
          <DropdownPopover aria-label="Choose app">
            <DropdownGroup label="Talking to">
              {APPS.map((a, i) => (
                <DropdownItem key={a.id} selected={a.id === appId} onSelect={() => onApp(a.id)}>
                  <Avatar size="sm" color={APP_TINT[i % APP_TINT.length]} initials={a.name.slice(0, 1)} />
                  <span className="min-w-0 text-start">
                    <span className="block text-body-medium text-text-primary">{a.name}</span>
                    <span className="block text-caption-1-regular text-text-secondary">{a.blurb}</span>
                  </span>
                </DropdownItem>
              ))}
            </DropdownGroup>
          </DropdownPopover>
        </Dropdown>
        <Chip color="soft" variant="caption" className="hidden sm:inline-flex" title="Budget (change it in Settings)">
          {budgetLabel(budget)}
        </Chip>
        <div className="ms-auto flex items-center gap-1.5">
          <Button variant="secondary" size="small" leadingIcon={RiFlowChart} className="xl:hidden" onClick={onShowSheet}>
            Route
          </Button>
          {!panelOpen && (
            <TooltipTrigger>
              <IconButton icon={RiLayoutRightLine} size="small" className="hidden xl:inline-flex" onClick={onShowPanel} aria-label="Show plan panel" />
              <Tooltip placement="bottom">Show plan panel</Tooltip>
            </TooltipTrigger>
          )}
        </div>
      </header>

      <div className="relative min-h-0 flex-1">
        <ScrollFade progress={fade.progress} />
        <div className="h-full overflow-y-auto overflow-x-hidden" onScroll={fade.onScroll}>
          <div className="mx-auto max-w-3xl space-y-8 px-4 py-6 sm:px-6">
            {state.order.length === 0 && (
              <div className="flex flex-col items-center pt-2 text-center">
                <div className="nr-hairline w-full max-w-72" aria-hidden>
                  <Hub intensity={0.6} label="One gateway, many apps" />
                </div>
                <h1 className="text-title-2-semibold text-text-primary">Ask anything.</h1>
                <p className="mt-2 max-w-md text-body-regular text-text-secondary">
                  NeuroRoute picks the cheapest path that is good enough, checks confidence, and escalates only when needed.
                </p>
                <div className="mt-6 flex w-full max-w-xl flex-wrap justify-center gap-2">
                  {prompts.map((p) => (
                    <button
                      key={p.text}
                      type="button"
                      onClick={() => usePrompt(p.text)}
                      title={`${p.level} example`}
                      className="flex max-w-full items-center gap-2 rounded-full border border-border-button-default bg-background-primary-default px-3 py-1.5 text-start text-body-2-regular text-text-secondary shadow-xs outline-none transition-colors hover:border-border-button-hover hover:text-text-primary focus-visible:ring-2 focus-visible:ring-border-focus-ring"
                    >
                      <span className={cx("size-2 shrink-0 rounded-full", LEVEL_DOT[p.level])} aria-hidden />
                      <span className="sr-only">{p.level}:</span>
                      <span className="truncate">{p.text}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
            {state.order.map((id) => {
              const t = state.turns[id];
              const q = splitQuestion(t.question);
              return (
                <motion.div
                  key={id}
                  className="space-y-4"
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.25, ease: "easeOut" }}
                >
                  <div className="flex flex-col items-end gap-2">
                    {q.file && <FileCard name={q.file} kind={fileKind(q.file)} />}
                    {q.text && (
                      <div className="max-w-[85%] whitespace-pre-wrap break-words rounded-3xl rounded-ee-lg bg-background-secondary-default px-4 py-2.5 text-body-regular text-text-primary">
                        {q.text}
                      </div>
                    )}
                  </div>
                  <AssistantTurn t={t} onRetry={onRetry} canRetry={canRetry} busy={busy} />
                </motion.div>
              );
            })}
            <div ref={bottom} />
          </div>
        </div>
      </div>

      <div className="px-3 pb-3 sm:px-4 sm:pb-4">
        {(file || fileError || voice.listening || voice.error) && (
          <div className="mx-auto mb-2 flex max-w-3xl flex-wrap items-center gap-2 px-1">
            {file && <FileCard name={file.name} kind={file.kind === "image" ? "image" : file.kind === "audio" ? "audio" : "doc"} onRemove={() => setFile(undefined)} />}
            {fileError && (
              <span role="alert" className="text-caption-1-medium text-text-error-primary">
                {fileError}
              </span>
            )}
            {voice.listening && (
              <span className="flex items-center gap-1.5 text-caption-1-regular text-text-secondary">
                <span className="size-2 animate-pulse rounded-full bg-red-500" aria-hidden />
                listening… {voice.interim}
              </span>
            )}
            {voice.error && (
              <span role="alert" className="text-caption-1-medium text-text-error-primary">
                {voice.error}
              </span>
            )}
          </div>
        )}
        <div className="mx-auto max-w-3xl rounded-3xl border border-border-button-default bg-background-primary-default p-2 shadow-xs transition-colors focus-within:border-border-button-hover">
          <div className="flex items-end gap-2">
            <textarea
              ref={box}
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKey}
              rows={1}
              placeholder="Message NeuroRoute"
              title="Enter to send, Shift+Enter for a new line"
              aria-label="Question"
              className="max-h-48 min-h-10 flex-1 resize-none bg-transparent px-2.5 py-2 text-body-regular text-text-primary outline-none placeholder:text-text-placeholder"
            />
          </div>
          <div className="flex items-center gap-1.5 pt-1">
            <Dropdown>
              <DropdownTrigger
                aria-label="Example prompts"
                className="flex h-8 items-center gap-1.5 rounded-full border border-border-button-default px-3 text-body-2-medium text-text-primary transition-colors hover:bg-background-primary-hover"
              >
                <RiSparkling2Line className="size-4 text-foreground-icon-secondary" aria-hidden />
                Actions
              </DropdownTrigger>
              <DropdownPopover aria-label="Example prompts" placement="top start" className="w-80">
                <DropdownGroup label={`Try with ${app.name}`}>
                  {prompts.map((p) => (
                    <DropdownItem key={p.text} onSelect={() => usePrompt(p.text)}>
                      <span className={cx("mt-1.5 size-2 shrink-0 self-start rounded-full", LEVEL_DOT[p.level])} aria-hidden />
                      <span className="min-w-0 text-start">
                        <span className="block text-caption-1-medium capitalize text-text-secondary">{p.level}</span>
                        <span className="block text-body-2-regular text-text-primary">{p.text}</span>
                      </span>
                    </DropdownItem>
                  ))}
                </DropdownGroup>
              </DropdownPopover>
            </Dropdown>
            <input
              ref={fileInput}
              type="file"
              accept={ACCEPT}
              hidden
              onChange={(e) => {
                void pick(e.target.files?.[0]);
                e.target.value = ""; // same file can be picked again
              }}
            />
            <button
              type="button"
              onClick={() => fileInput.current?.click()}
              disabled={busy}
              aria-label="Attach photo, audio or document"
              title="Attach photo, audio or document"
              className="flex h-8 items-center gap-1.5 rounded-full border border-border-button-default px-3 text-body-2-medium text-text-primary outline-none transition-colors hover:bg-background-primary-hover focus-visible:ring-2 focus-visible:ring-border-focus-ring disabled:opacity-50"
            >
              <RiAttachment2 className="size-4 text-foreground-icon-secondary" aria-hidden />
              Attach
            </button>
            <ModelChip turn={lastTurn} />
            <div className="ms-auto flex items-center gap-1.5">
              <VoiceInput base={text} onText={setText} disabled={busy} onStatus={setVoice} />
              {busy ? (
                <button
                  type="button"
                  onClick={onStop}
                  aria-label="Stop"
                  className="grid size-9 place-items-center rounded-full bg-text-primary text-background-primary-default outline-none transition-opacity hover:opacity-85 focus-visible:ring-2 focus-visible:ring-border-focus-ring focus-visible:ring-offset-2"
                >
                  <RiStopFill className="size-4" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={submit}
                  disabled={!text.trim() && !file}
                  aria-label="Send"
                  className="grid size-9 place-items-center rounded-full bg-text-primary text-background-primary-default outline-none transition-opacity hover:opacity-85 focus-visible:ring-2 focus-visible:ring-border-focus-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-30"
                >
                  <RiArrowUpLine className="size-5" />
                </button>
              )}
            </div>
          </div>
        </div>
        <div className="mx-auto mt-1.5 max-w-3xl px-2 text-center text-caption-2-regular text-text-secondary">
          {app.name} · {budgetLabel(budget)}<span className="hidden sm:inline"> · Enter to send, Shift+Enter for a new line</span>
        </div>
      </div>
    </section>
  );
}
