// Split a shown question into its text and the attached file name (T-08.09).
// chat/attach.displayQuestion writes "text\n📎 name" (or "📎 name" alone).

const MARK = "📎 ";

export function splitQuestion(q: string): { text: string; file?: string } {
  const i = q.lastIndexOf(MARK);
  if (i < 0 || (i > 0 && q[i - 1] !== "\n")) return { text: q };
  const file = q.slice(i + MARK.length).trim();
  if (!file || file.includes("\n")) return { text: q };
  return { text: q.slice(0, Math.max(0, i - 1)).trimEnd(), file };
}

/** Icon kind from the file name, for the attachment card. */
export function fileKind(name: string): "image" | "audio" | "doc" {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  if (["png", "jpg", "jpeg", "webp", "gif"].includes(ext)) return "image";
  if (["mp3", "wav", "m4a", "ogg", "webm", "flac"].includes(ext)) return "audio";
  return "doc";
}
