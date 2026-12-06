import { RiExternalLinkLine, RiFileTextLine, RiGlobalLine } from "@remixicon/react";
import { Popover, PopoverTrigger } from "@/components/base/popover/popover";
import { safeUrl, splitCitations } from "../chat/citations";
import type { Source } from "../chat/types";

/** Body of a source: kind, title, section, quote, link. Shared by the [n] popover and the source cards. */
function SourceDetail({ n, source }: { n: number; source: Source }) {
  const url = safeUrl(source.url);
  return (
    <div className="flex flex-col gap-1.5 text-body-2-regular">
      <span className="flex items-center gap-1.5 text-caption-1-medium text-text-secondary">
        {source.kind === "web" ? <RiGlobalLine className="size-3.5" /> : <RiFileTextLine className="size-3.5" />}[{n}] {source.kind === "web" ? "Web result" : "Document"}
      </span>
      <span className="text-body-medium text-text-primary">{source.title}</span>
      {source.section && source.section !== source.title && <span className="text-text-secondary">§ {source.section}</span>}
      {source.snippet && <span className="leading-relaxed text-text-primary">“{source.snippet}”</span>}
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-1 truncate text-accent-600 underline-offset-2 hover:underline dark:text-accent-400">
          <RiExternalLinkLine className="size-3.5 shrink-0" />
          <span className="truncate">{url}</span>
        </a>
      ) : (
        source.source && <span className="truncate text-text-secondary">{source.source}</span>
      )}
    </div>
  );
}

/** One [n] marker; click opens the source (T-08.07). BoardUI popover: Esc / outside click close, focus returns. */
function Cite({ n, source }: { n: number; source: Source }) {
  return (
    <PopoverTrigger>
      <button
        type="button"
        aria-label={`Source ${n}: ${source.title}`}
        className="mx-0.5 inline-grid h-4 min-w-4 place-items-center rounded-md bg-accent-50 px-1 align-super text-[10px] font-semibold leading-none text-accent-700 outline-none hover:bg-accent-100 focus-visible:ring-2 focus-visible:ring-border-focus-ring dark:bg-accent-950 dark:text-accent-300"
      >
        {n}
      </button>
      <Popover showArrow placement="top" className="w-80" aria-label={`Source ${n}`}>
        <SourceDetail n={n} source={source} />
      </Popover>
    </PopoverTrigger>
  );
}

export function Answer({ text, sources }: { text: string; sources: Source[] }) {
  return (
    <div className="whitespace-pre-wrap break-words text-body-regular leading-relaxed text-text-primary">
      {splitCitations(text, sources).map((p, i) => ("n" in p ? <Cite key={i} n={p.n} source={p.source} /> : <span key={i}>{p.text}</span>))}
    </div>
  );
}

/** Source cards under an answer (only the ones the answer cites, else all). */
export function SourceCards({ sources }: { sources: Source[] }) {
  const shown = sources.some((s) => s.cited) ? sources.filter((s) => s.cited) : sources;
  if (!shown.length) return null;
  return (
    <ul className="mt-3 flex flex-wrap gap-2" aria-label="Sources">
      {shown.map((s) => (
        <li key={s.n}>
          <PopoverTrigger>
            <button
              type="button"
              className="flex max-w-60 items-center gap-2 rounded-xl border border-border-button-default bg-background-primary-default px-2.5 py-1.5 text-start shadow-xs outline-none hover:border-border-button-hover hover:bg-background-primary-hover focus-visible:ring-2 focus-visible:ring-border-focus-ring"
            >
              <span className="grid size-6 shrink-0 place-items-center rounded-lg bg-background-secondary-default text-foreground-icon-secondary">
                {s.kind === "web" ? <RiGlobalLine className="size-3.5" /> : <RiFileTextLine className="size-3.5" />}
              </span>
              <span className="min-w-0">
                <span className="block truncate text-caption-1-medium text-text-primary">{s.title}</span>
                <span className="block truncate text-caption-2-regular text-text-secondary">[{s.n}] {s.kind === "web" ? "Web" : "Document"}</span>
              </span>
            </button>
            <Popover showArrow placement="top" className="w-80" aria-label={`Source ${s.n}`}>
              <SourceDetail n={s.n} source={s} />
            </Popover>
          </PopoverTrigger>
        </li>
      ))}
    </ul>
  );
}
