// Source "site marks" for the thinking log (T-08.09, Web Search look). Pure, tested.
import { safeUrl } from "../chat/citations";
import type { Source } from "../chat/types";

/** Short place name: web host without "www.", else the doc file name, else the title. */
export function sourceHost(s: Pick<Source, "url" | "source" | "title">): string {
  const u = safeUrl(s.url);
  if (u) {
    try {
      return new URL(u).hostname.replace(/^www\./, "");
    } catch {
      /* fall through */
    }
  }
  if (s.source) return s.source.split(/[\\/]/).pop() || s.source;
  return s.title;
}

/** One letter for the round mark (uppercase, a–z/0–9, else "•"). */
export function markLetter(host: string): string {
  const m = host.match(/[a-z0-9]/i);
  return m ? m[0].toUpperCase() : "•";
}

/** Sources the answer cites; all of them when none is marked cited. */
export function shownSources<T extends Pick<Source, "cited">>(sources: T[]): T[] {
  return sources.some((s) => s.cited) ? sources.filter((s) => s.cited) : sources;
}
