// Per-app demo API keys (T-05.02). Set per deploy as Vercel env vars:
// VITE_DEMO_KEY_SUPPORT_BOT, VITE_DEMO_KEY_AR_ASSISTANT, VITE_DEMO_KEY_VENTUREXR_TUTOR.
// They ship inside the browser bundle, so they are public demo keys: the
// backend's per-app rate limit is what protects quota. Revoke with the admin CLI.

type Env = Record<string, string | undefined>;

export function envName(appId: string): string {
  return `VITE_DEMO_KEY_${appId.toUpperCase()}`;
}

/** The demo key for an app, or null if not set (blank counts as unset). */
export function demoKey(appId: string, env: Env = import.meta.env as Env): string | null {
  const key = env[envName(appId)]?.trim();
  return key ? key : null;
}

/** Request headers for an app: JSON + `Authorization: Bearer <key>` when a key is set. */
export function authHeaders(appId: string, env?: Env): Record<string, string> {
  const key = demoKey(appId, env);
  return key
    ? { "Content-Type": "application/json", Authorization: `Bearer ${key}` }
    : { "Content-Type": "application/json" };
}
