// Split an answer into text and [n] citation parts (T-08.07). Pure, tested.

import type { Source } from "./types";

export type Part = { text: string } | { n: number; source: Source };

// [1] / [1, 2] always; (1) / (1, 2) too, since some models cite that way (only when source n exists).
// 【1】 too: gpt-oss cites with these brackets (live 7 Dec).
const CITE = /[[【](\d+(?:\s*,\s*\d+)*)[\]】]|\((\d+(?:\s*,\s*\d+)*)\)/g;

/** "[1]", "[1][2]", "[1, 2]" and "(1)" become citation parts when source n exists; anything else stays text. */
export function splitCitations(answer: string, sources: Source[]): Part[] {
  const byN = new Map(sources.map((s) => [s.n, s]));
  const out: Part[] = [];
  let last = 0;
  const pushText = (t: string) => {
    if (!t) return;
    const prev = out[out.length - 1];
    if (prev && "text" in prev) prev.text += t;
    else out.push({ text: t });
  };
  for (const m of answer.matchAll(CITE)) {
    const ns = (m[1] ?? m[2]).split(",").map((x) => Number(x.trim()));
    if (!ns.every((n) => byN.has(n))) continue; // e.g. "[2024]" or a source we don't have
    pushText(answer.slice(last, m.index));
    for (const n of ns) out.push({ n, source: byN.get(n)! });
    last = m.index! + m[0].length;
  }
  pushText(answer.slice(last));
  return out;
}

/** Only http(s) links are clickable (no javascript: etc. from model/tool output). */
export function safeUrl(url: string | undefined): string | undefined {
  if (!url) return undefined;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : undefined;
  } catch {
    return undefined;
  }
}
