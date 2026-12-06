import { RiMicLine, RiMicOffLine, RiStopFill } from "@remixicon/react";
import { useEffect, useRef, useState } from "react";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Tooltip, TooltipTrigger } from "@/components/base/tooltip/tooltip";
import { cx } from "@/utils/cx";
import { errorMessage, getRecognition, joinTranscript, type RecognitionLike } from "./speech";

type Props = {
  /** Text in the box when the mic was pressed; heard words are added after it. */
  base: string;
  onText: (text: string) => void;
  lang?: string; // BCP-47, e.g. "en-IN", "hi-IN"
  /** True while the question is being sent: listening stops, the mic is disabled. */
  disabled?: boolean;
  /** Live status line ("listening…", errors) goes here, e.g. above the composer. */
  onStatus?: (s: { listening: boolean; interim: string; error: string | null }) => void;
};

/** Mic button: live speech -> text in the question box (browser speech API). */
export function VoiceInput({ base, onText, lang = "en-IN", disabled = false, onStatus }: Props) {
  const Ctor = getRecognition(window);
  const rec = useRef<RecognitionLike | null>(null);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => () => rec.current?.stop(), []); // stop on unmount
  useEffect(() => {
    // sent: words that arrive late must not change the question
    if (disabled && rec.current) {
      rec.current.onresult = null;
      rec.current.stop();
    }
  }, [disabled]);
  useEffect(() => onStatus?.({ listening, interim, error }), [listening, interim, error, onStatus]);

  if (!Ctor) {
    return (
      <TooltipTrigger>
        <IconButton icon={RiMicOffLine} size="small" className="rounded-full border-transparent shadow-none" aria-label="Live voice needs Chrome or Edge" />
        <Tooltip>Live voice needs Chrome or Edge.</Tooltip>
      </TooltipTrigger>
    );
  }

  const start = () => {
    const r = new Ctor();
    r.lang = lang;
    r.continuous = true;
    r.interimResults = true;
    const prefix = base.trim() ? base.trim() + " " : "";
    r.onresult = (e) => {
      const { final, interim } = joinTranscript(e.results);
      onText(prefix + final);
      setInterim(interim);
    };
    r.onerror = (e) => setError(errorMessage(e.error));
    r.onend = () => {
      setListening(false);
      setInterim("");
    };
    setError(null);
    rec.current = r;
    try {
      r.start();
      setListening(true);
    } catch {
      setError("Could not start the microphone. Try again.");
    }
  };

  return (
    <TooltipTrigger>
      <IconButton
        icon={listening ? RiStopFill : RiMicLine}
        size="small"
        onClick={() => (listening ? rec.current?.stop() : start())}
        disabled={disabled}
        aria-pressed={listening}
        aria-label={listening ? "Stop listening" : "Speak your question (live)"}
        className={cx("rounded-full border-transparent shadow-none", listening && "bg-status-rose-background text-status-rose-text")}
      />
      <Tooltip>{listening ? "Stop listening" : "Speak your question"}</Tooltip>
    </TooltipTrigger>
  );
}
