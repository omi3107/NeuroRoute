import { useEffect, useRef, useState } from "react";
import { safeUrl, splitCitations } from "../chat/citations";
import type { Source } from "../chat/types";

/** One [n] marker; click opens the source section (T-08.07). Esc / outside click closes. */
function Cite({ n, source }: { n: number; source: Source }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState({ left: 0, top: 0, above: false });
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", off);
    document.addEventListener("keydown", esc);
    const close = () => setOpen(false); // fixed popover would drift on scroll/resize
    window.addEventListener("scroll", close, true);
    window.addEventListener("resize", close);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("resize", close);
      document.removeEventListener("mousedown", off);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  const url = safeUrl(source.url);
  return (
    <span ref={box} className="relative inline-block">
      <button
        type="button"
        onClick={(e) => {
          // fixed position, clamped to the window: the chat column scrolls and would clip it
          const r = e.currentTarget.getBoundingClientRect();
          const W = 288;
          const above = r.bottom + 220 > window.innerHeight;
          setPos({ left: Math.max(8, Math.min(r.left, window.innerWidth - W - 8)), top: above ? r.top - 4 : r.bottom + 4, above });
          setOpen((o) => !o);
        }}
        aria-expanded={open}
        aria-label={`Source ${n}: ${source.title}`}
        className="mx-0.5 rounded bg-accent/15 px-1 align-super text-[10px] font-medium text-accent hover:bg-accent/30"
      >
        {n}
      </button>
      {open && (
        <span
          role="dialog"
          style={{ left: pos.left, top: pos.top, transform: pos.above ? "translateY(-100%)" : undefined }}
          className="fixed z-50 block w-72 whitespace-normal rounded-lg border border-line bg-panel p-3 text-xs shadow-xl">
          <span className="block text-[10px] uppercase tracking-wide text-muted">
            [{n}] {source.kind === "web" ? "Web result" : "Document"}
          </span>
          <span className="mt-0.5 block font-medium text-fg">{source.title}</span>
          {source.section && source.section !== source.title && <span className="block text-muted">§ {source.section}</span>}
          {source.snippet && <span className="mt-2 block leading-relaxed text-fg/90">“{source.snippet}”</span>}
          {url ? (
            <a href={url} target="_blank" rel="noopener noreferrer" className="mt-2 block truncate text-accent underline">
              {url}
            </a>
          ) : (
            source.source && <span className="mt-2 block truncate text-muted">{source.source}</span>
          )}
        </span>
      )}
    </span>
  );
}

export function Answer({ text, sources }: { text: string; sources: Source[] }) {
  return (
    <div className="whitespace-pre-wrap break-words leading-relaxed">
      {splitCitations(text, sources).map((p, i) => ("n" in p ? <Cite key={i} n={p.n} source={p.source} /> : <span key={i}>{p.text}</span>))}
    </div>
  );
}
