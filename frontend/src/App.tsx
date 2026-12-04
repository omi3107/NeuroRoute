import { useEffect, useState } from "react";

// Backend URL is set per deploy (Vercel env var VITE_API_URL); local dev default.
// Blank counts as unset; a trailing "/" is dropped so we never call "//health".
const API_URL = (import.meta.env.VITE_API_URL || "http://127.0.0.1:8000").trim().replace(/\/+$/, "");

type Health = { status: string; version: string; config_loaded: boolean; db: string };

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
    <main style={{ fontFamily: "system-ui, sans-serif", maxWidth: 560, margin: "48px auto", padding: "0 16px" }}>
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
    </main>
  );
}
