// Build-time config from Vite env vars (Vercel project settings / frontend/.env.local).

type Env = Record<string, string | undefined>;

/** Backend URL: VITE_API_URL, blank = local default, trailing "/" dropped. */
export function apiUrl(env: Env = import.meta.env as Env): string {
  return (env.VITE_API_URL?.trim() || "http://127.0.0.1:8000").replace(/\/+$/, "");
}

/** VITE_MOCK=1 streams fake events in the browser: no backend, no model quota. */
export function mockEnabled(env: Env = import.meta.env as Env): boolean {
  return env.VITE_MOCK?.trim() === "1";
}

export const APPS = [
  { id: "support_bot", name: "Support bot", blurb: "Customer help desk" },
  { id: "ar_assistant", name: "AR assistant", blurb: "Hands-free field help" },
  { id: "venturexr_tutor", name: "VentureXR tutor", blurb: "Kids' learning buddy" },
] as const;
