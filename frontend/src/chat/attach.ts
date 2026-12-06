// Uploads (T-08.07): pick kind + size check + request body field. Pure, tested.
// Backend limits (config limits:): image 5 MB, audio 25 MB, document 10 MB.
// Code input is not accepted by the backend yet (normalizer NOT_YET), so no code upload.

export type Kind = "image" | "audio" | "document";
export type Attachment = { kind: Kind; name: string; size: number; dataUrl: string };

export const LIMIT_MB: Record<Kind, number> = { image: 5, audio: 25, document: 10 };
export const ACCEPT = "image/jpeg,image/png,image/webp,audio/*,.mp3,.m4a,.wav,.ogg,.webm,.flac,.pdf,.docx,.txt,.md";

const IMAGE = ["image/jpeg", "image/png", "image/webp"];
const DOC_EXT = [".pdf", ".docx", ".txt", ".md"];
const AUDIO_EXT = [".mp3", ".m4a", ".wav", ".ogg", ".opus", ".webm", ".flac"];

const ext = (name: string) => {
  const i = name.lastIndexOf(".");
  return i < 0 ? "" : name.slice(i).toLowerCase();
};

/** Which input this file is, or a friendly error. */
export function classify(file: { name: string; type: string; size: number }): { ok: true; kind: Kind } | { ok: false; error: string } {
  const e = ext(file.name);
  let kind: Kind | null = null;
  if (IMAGE.includes(file.type) || [".jpg", ".jpeg", ".png", ".webp"].includes(e)) kind = "image";
  else if (file.type.startsWith("audio/") || AUDIO_EXT.includes(e)) kind = "audio";
  else if (DOC_EXT.includes(e)) kind = "document";
  if (!kind) return { ok: false, error: `Can't use "${file.name}". Supported: JPEG/PNG/WebP photos, audio, PDF/DOCX/TXT/MD.` };
  if (file.size === 0) return { ok: false, error: `"${file.name}" is empty.` };
  if (file.size > LIMIT_MB[kind] * 1024 * 1024) return { ok: false, error: `"${file.name}" is over the ${LIMIT_MB[kind]} MB ${kind} limit.` };
  return { ok: true, kind };
}

/** Request fields for the attachment (backend accepts a data: URL prefix for image/audio). */
export function attachBody(a: Attachment | undefined): Record<string, unknown> {
  if (!a) return {};
  if (a.kind === "document") return { document: { data: a.dataUrl.replace(/^data:[^,]*,/, ""), filename: a.name } };
  return { [a.kind]: a.dataUrl };
}

/** What the chat shows as the user's message. */
export function displayQuestion(text: string, a: Attachment | undefined): string {
  const t = text.trim();
  if (!a) return t;
  return t ? `${t}\n📎 ${a.name}` : `📎 ${a.name}`;
}

export function readDataUrl(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(r.error ?? new Error("could not read file"));
    r.readAsDataURL(file);
  });
}
