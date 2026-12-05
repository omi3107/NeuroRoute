import { useEffect, useRef, useState } from "react";
import { errorMessage, getRecognition, joinTranscript, type RecognitionLike } from "./speech";

type Props = {
  /** Text in the box when the mic was pressed; heard words are added after it. */
  base: string;
  onText: (text: string) => void;
  lang?: string; // BCP-47, e.g. "en-IN", "hi-IN"
  /** True while the question is being sent: listening stops, the mic is disabled. */
  disabled?: boolean;
};

/** Mic button: live speech -> text in the question box (browser speech API). */
export function VoiceInput({ base, onText, lang = "en-IN", disabled = false }: Props) {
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

  if (!Ctor) return <small>Live voice needs Chrome or Edge.</small>;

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
    <span>
      <button
        type="button"
        onClick={() => (listening ? rec.current?.stop() : start())}
        disabled={disabled}
        aria-pressed={listening}
        title="Speak your question (live)"
      >
        {listening ? "■ Stop" : "🎤 Speak"}
      </button>
      {listening && <small style={{ marginLeft: 8, color: "#666" }}>listening… {interim}</small>}
      {error && <small style={{ marginLeft: 8, color: "crimson" }}>{error}</small>}
    </span>
  );
}
