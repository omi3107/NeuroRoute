// Live voice typing with the browser's own speech recognition (Web Speech API).
// Words appear while you speak; the result is plain text sent like a typed
// question. Chrome/Edge send the audio to their own cloud service for this; it
// is NOT our Groq Whisper path (that one takes uploaded audio files). Firefox
// has no support, so the mic button is hidden there.

/** One recognition result: alternatives by index (we use the best, 0). */
export type ResultLike = { isFinal: boolean; 0: { transcript: string } };

export type RecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((e: { results: ArrayLike<ResultLike> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
};

export type RecognitionCtor = new () => RecognitionLike;

/** The browser's recognition class, or null if it has none. */
export function getRecognition(win: object): RecognitionCtor | null {
  const w = win as { SpeechRecognition?: unknown; webkitSpeechRecognition?: unknown };
  return ((w.SpeechRecognition ?? w.webkitSpeechRecognition) as RecognitionCtor | undefined) ?? null;
}

const tidy = (s: string) => s.replace(/\s+/g, " ").trim();

/** All results of one session -> settled text + text still being heard. */
export function joinTranscript(results: ArrayLike<ResultLike>): { final: string; interim: string } {
  const final: string[] = [];
  const interim: string[] = [];
  for (let i = 0; i < results.length; i++) {
    (results[i].isFinal ? final : interim).push(results[i][0].transcript);
  }
  return { final: tidy(final.join(" ")), interim: tidy(interim.join(" ")) };
}

const MESSAGES: Record<string, string> = {
  "not-allowed": "Microphone is blocked. Allow it in the browser's site settings.",
  "service-not-allowed": "Microphone is blocked. Allow it in the browser's site settings.",
  "no-speech": "No speech heard. Try again closer to the mic.",
  "audio-capture": "No microphone found.",
  network: "Speech service unreachable (needs internet).",
};

export function errorMessage(code: string): string {
  return MESSAGES[code] ?? `Voice input error: ${code}`;
}
