// Tiny, safe Markdown subset for answers. Pure, tested. No HTML is ever produced from
// model text: the view turns these nodes into React elements (text is escaped by React).
// Supported: paragraphs, "#" headings, "-"/"*"/"1." lists, **bold**, *italic*/_italic_,
// `code`, [text](http(s) url). Anything else stays as plain text.

import { safeUrl } from "./citations";

export type Inline =
  | { t: "text"; v: string }
  | { t: "b"; v: string }
  | { t: "i"; v: string }
  | { t: "code"; v: string }
  | { t: "link"; v: string; href: string };

export type Block =
  | { t: "p"; inl: Inline[] }
  | { t: "h"; inl: Inline[] }
  | { t: "ul"; items: Inline[][] }
  | { t: "ol"; items: Inline[][]; start: number };

// Order matters: code first (its content is literal), then links, bold, italic.
const INLINE = /`([^`\n]+)`|\[([^\]\n]+)\]\(([^)\s]+)\)|\*\*([^*\n]+?)\*\*|__([^_\n]+?)__|(?<![\w*])\*([^*\n]+?)\*(?!\w)|(?<![\w_])_([^_\n]+?)_(?!\w)/g;

export function inline(s: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  const text = (v: string) => {
    if (!v) return;
    const prev = out[out.length - 1];
    if (prev?.t === "text") prev.v += v;
    else out.push({ t: "text", v });
  };
  for (const m of s.matchAll(INLINE)) {
    const [whole, code, linkText, href, b1, b2, i1, i2] = m;
    text(s.slice(last, m.index));
    if (code !== undefined) out.push({ t: "code", v: code });
    else if (linkText !== undefined) {
      const url = safeUrl(href);
      if (url) out.push({ t: "link", v: linkText, href: url });
      else text(whole); // e.g. "[1](javascript:…)" or a plain "[note](x)": keep as text
    } else if (b1 ?? b2) out.push({ t: "b", v: (b1 ?? b2)! });
    else out.push({ t: "i", v: (i1 ?? i2)! });
    last = m.index! + whole.length;
  }
  text(s.slice(last));
  return out;
}

// any indent: models nest "    *   step" under numbered items (live 7 Dec)
const UL = /^\s*[-*•]\s+(.*)$/;
const OL = /^\s{0,3}(\d{1,3})[.)]\s+(.*)$/;
const H = /^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$/;

// Models sometimes answer in LaTeX ("\[ 31 \;-\; 6 \]"). We don't ship a maths renderer,
// so turn the common commands into plain readable text: "31 − 6". Unknown commands keep
// their name without the backslash.
const TEX_SYMBOLS: Record<string, string> = {
  times: "×", cdot: "·", div: "÷", pm: "±", le: "≤", leq: "≤", ge: "≥", geq: "≥",
  neq: "≠", ne: "≠", approx: "≈", to: "→", rightarrow: "→", infty: "∞", pi: "π",
  degree: "°", circ: "°", percent: "%",
};

export function plainMath(src: string): string {
  // Only text that clearly holds LaTeX: a Windows path like C:\Users stays as it is.
  if (!/\\[[(]|\$\$|\\(?:[dt]?frac|times|cdot|div|sqrt|text|boxed)\b/.test(src)) return src;
  let s = src
    .replace(/\\\[|\\\]|\$\$/g, "\n\n") // display maths -> its own paragraph
    .replace(/\\\(|\\\)/g, "")
    .replace(/\\[;,!: ]|\\q?quad\b/g, " ") // spacing commands
    .replace(/\\(?:left|right|displaystyle)\b/g, "")
    .replace(/\\%/g, "%")
    .replace(/\\\$/g, "$");
  for (let i = 0; i < 3; i++) {
    // nested \frac / \sqrt / \text, innermost first
    s = s
      .replace(/\\[dt]?frac\{([^{}]*)\}\{([^{}]*)\}/g, "($1)/($2)")
      .replace(/\\sqrt\{([^{}]*)\}/g, "√($1)")
      .replace(/\\(?:text|mathrm|mathbf|textbf|operatorname)\{([^{}]*)\}/g, "$1")
      .replace(/\\boxed\{([^{}]*)\}/g, "$1");
  }
  s = s
    .replace(/\\([a-zA-Z]+)/g, (_, name: string) => TEX_SYMBOLS[name] ?? name)
    .replace(/\(([\w.]+)\)\/\(([\w.]+)\)/g, "$1/$2") // (3)/(4) -> 3/4
    .replace(/\^\{([^{}]*)\}/g, "^$1")
    .replace(/(\d) +- +(?=\d)/g, "$1 − ") // spaced minus only: dates like 2026-12-07 stay
    .replace(/[ \t]{2,}/g, " ")
    .replace(/[ \t]+\n|\n[ \t]+/g, "\n")
    .replace(/\n{3,}/g, "\n\n");
  return s.trim();
}

export function parseMarkdown(src: string): Block[] {
  src = plainMath(src);
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length) blocks.push({ t: "p", inl: inline(para.join("\n")) });
    para = [];
  };
  for (const line of src.replace(/\r\n?/g, "\n").split("\n")) {
    const ul = UL.exec(line);
    const ol = OL.exec(line);
    const h = H.exec(line);
    if (!line.trim()) flush();
    else if (h) {
      flush();
      blocks.push({ t: "h", inl: inline(h[1]) });
    } else if (ul) {
      flush();
      const prev = blocks[blocks.length - 1];
      if (prev?.t === "ul") prev.items.push(inline(ul[1]));
      else blocks.push({ t: "ul", items: [inline(ul[1])] });
    } else if (ol) {
      flush();
      const prev = blocks[blocks.length - 1];
      if (prev?.t === "ol") prev.items.push(inline(ol[2]));
      else blocks.push({ t: "ol", items: [inline(ol[2])], start: Number(ol[1]) });
    } else para.push(line);
  }
  flush();
  return blocks;
}
