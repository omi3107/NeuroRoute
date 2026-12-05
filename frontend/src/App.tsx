import { useEffect, useState } from "react";
import { authHeaders } from "./api/demoKeys";
import { VoiceInput } from "./voice/VoiceInput";

// Backend URL is set per deploy (Vercel env var VITE_API_URL); local dev default.
// Blank counts as unset; a trailing "/" is dropped so we never call "//health".
const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");

type Health = { status: string; version: string; config_loaded: boolean; db: string };
type Answer = {
  answer: string;
  confidence: number;
  low_confidence: boolean;
  trace: { totals: { cost_usd_est: number; ms: number } };
};

const APPS = [
  ["support_bot", "Support bot"],
  ["ar_assistant", "AR assistant"],
  ["venturexr_tutor", "VentureXR kids' tutor"],
] as const;

export function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ms, setMs] = useState<number | null>(null);

  useEffect(() => {
    const start = performance.now();
    fetch(`${API_URL}/health`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((h: Health) => setHealth(h))
      .catch((e: Error) => setError(e.message))
      .finally(() => setMs(Math.round(performance.now() - start)));
  }, []);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", maxWidth: 640, margin: "48px auto", padding: "0 16px" }}>
      <h1>NeuroRoute</h1>
      <p>Self-optimizing AI inference gateway. Backend: <code>{API_URL}</code></p>
      {!health && !error && <p>Checking backend… (a sleeping free server can take ~1 min)</p>}
      {error && <p style={{ color: "crimson" }}>Backend unreachable: {error}</p>}
      {health && (
        <ul>
          <li>status: <b>{health.status}</b></li>
          <li>version: {health.version}</li>
          <li>config loaded: {String(health.config_loaded)}</li>
          <li>db: <b style={{ color: health.db === "ok" ? "green" : "crimson" }}>{health.db}</b></li>
        </ul>
      )}
      {ms !== null && <p>Response time: {ms} ms</p>}
      <Ask />
    </main>
  );
}

/** Minimal ask box (the full chat UI is T-08.01): type or speak, then send. */
function Ask() {
  const [app, setApp] = useState<string>(APPS[0][0]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<Answer | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const send = async () => {
    setBusy(true);
    setErr(null);
    setOut(null);
    try {
      const r = await fetch(`${API_URL}/v1/infer`, {
        method: "POST",
        headers: authHeaders(app),
        body: JSON.stringify({ app_id: app, text }),
      });
      const body = await r.json().catch(() => ({ detail: `HTTP ${r.status}` }));
      if (!r.ok) throw new Error(typeof body.detail === "string" ? body.detail : `HTTP ${r.status}`);
      setOut(body as Answer);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section style={{ borderTop: "1px solid #ddd", paddingTop: 16 }}>
      <h2>Ask</h2>
      <select value={app} onChange={(e) => setApp(e.target.value)} aria-label="App">
        {APPS.map(([id, name]) => (
          <option key={id} value={id}>{name}</option>
        ))}
      </select>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={3}
        placeholder="Type or speak your question"
        aria-label="Question"
        style={{ display: "block", width: "100%", margin: "8px 0" }}
      />
      <button type="button" onClick={send} disabled={busy || !text.trim()}>
        {busy ? "Thinking…" : "Send"}
      </button>{" "}
      <VoiceInput base={text} onText={setText} disabled={busy} />
      {err && <p style={{ color: "crimson" }}>{err}</p>}
      {out && (
        <div>
          <p style={{ whiteSpace: "pre-wrap" }}>{out.answer}</p>
          <small>
            reliability {out.confidence.toFixed(2)}
            {out.low_confidence ? " (low)" : ""} · ${out.trace.totals.cost_usd_est.toFixed(5)} ·{" "}
            {Math.round(out.trace.totals.ms)} ms
          </small>
        </div>
      )}
    </section>
  );
}
