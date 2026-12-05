"""Parse a document file (Markdown, TXT, PDF) into heading-based sections.

Every format ends up as Markdown text, then one parser splits it:
- headings (`#`..`######`) open sections; the heading trail is the section path;
- blank lines separate blocks; a list, a table or a code fence stays one block;
- Markdown front matter (`---` YAML `---`) becomes document metadata.
PDF goes through PyMuPDF4LLM (keeps headings, lists, tables), then running
headers/footers and page numbers are dropped before parsing.
"""

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

SUPPORTED = {".md", ".markdown", ".txt", ".pdf"}

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_PAGE_NUMBER = re.compile(r"^(page\s*)?\d+(\s*(of|/)\s*\d+)?$", re.IGNORECASE)


@dataclass
class Section:
    path: list[str]  # heading trail, e.g. ["Guide", "Battery", "Charging"]
    level: int  # heading level (1-6); 0 = text before any heading
    blocks: list[str] = field(default_factory=list)


@dataclass
class ParsedDoc:
    title: str
    sections: list[Section]
    meta: dict[str, Any] = field(default_factory=dict)  # front matter minus title


def _front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            try:
                data = yaml.safe_load("\n".join(lines[1:i])) or {}
            except yaml.YAMLError:
                return {}, text
            if not isinstance(data, dict):
                return {}, text
            # Dates come back as date objects: keep metadata JSON-friendly.
            meta = {
                str(k): v.isoformat() if isinstance(v, date | datetime) else v
                for k, v in data.items()
            }
            return meta, "\n".join(lines[i + 1 :])
    return {}, text


def parse_markdown(
    text: str, *, fallback_title: str = "untitled", title: str | None = None
) -> ParsedDoc:
    """Markdown (or plain text) -> title + sections. `title` overrides the
    front matter / first `#` heading; `fallback_title` is used when neither exists."""
    meta, body = _front_matter(text.replace("\r\n", "\n").replace("\x00", ""))
    fm_title = meta.pop("title", None)

    raw: list[tuple[int, str] | str] = []  # (level, heading) or a block
    block: list[str] = []
    in_fence = False

    def flush() -> None:
        if block and any(line.strip() for line in block):
            raw.append("\n".join(block).strip("\n"))
        block.clear()

    for line in body.split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
            block.append(line)
            if not in_fence:
                flush()
            continue
        if in_fence:
            block.append(line)
            continue
        m = _HEADING.match(line)
        if m:
            flush()
            raw.append((len(m.group(1)), m.group(2).strip()))
        elif not line.strip():
            flush()
        else:
            block.append(line.rstrip())
    flush()

    first_h1 = next((h for lvl, h in (r for r in raw if isinstance(r, tuple)) if lvl == 1), None)
    doc_title = title or fm_title or first_h1 or fallback_title

    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    current = Section(path=[doc_title], level=0)
    for item in raw:
        if isinstance(item, tuple):
            if current.blocks:
                sections.append(current)
            level, heading = item
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, heading))
            current = Section(path=[h for _, h in stack], level=level)
        else:
            current.blocks.append(item)
    if current.blocks:
        sections.append(current)
    return ParsedDoc(title=str(doc_title), sections=sections, meta=meta)


def _norm(block: str) -> str:
    return re.sub(r"\d+", "#", " ".join(block.split()).lower())


def _is_edge_candidate(block: str) -> bool:
    """Running headers/footers are short, non-heading lines."""
    return len(block) <= 120 and not block.lstrip().startswith("#")


def _drop_headers_footers(pages: list[str]) -> list[str]:
    """Drop the first/last block of a page if it is a page number or the same
    short text (digits ignored) appears there on at least half the pages."""
    page_blocks = [[b.strip() for b in re.split(r"\n\s*\n", p) if b.strip()] for p in pages]

    def edge_idx(blocks: list[str]) -> set[int]:
        idx = {0, len(blocks) - 1} if blocks else set()
        return {i for i in idx if _is_edge_candidate(blocks[i])}

    seen: dict[str, int] = {}
    for blocks in page_blocks:
        for key in {_norm(blocks[i]) for i in edge_idx(blocks)}:
            seen[key] = seen.get(key, 0) + 1
    need = max(2, math.ceil(len(pages) / 2))
    repeated = {k for k, n in seen.items() if n >= need}

    out = []
    for blocks in page_blocks:
        edges = edge_idx(blocks)
        kept = [
            b
            for i, b in enumerate(blocks)
            if not (i in edges and (_norm(b) in repeated or _PAGE_NUMBER.match(b)))
        ]
        out.append("\n\n".join(kept))
    return out


def pdf_pages_markdown(pdf) -> list[str]:
    """An open pymupdf Document -> Markdown per page, running headers/footers dropped."""
    import pymupdf4llm  # local: slow import, only needed for PDFs

    pages = [c["text"] for c in pymupdf4llm.to_markdown(pdf, page_chunks=True)]
    return _drop_headers_footers(pages)


def _parse_pdf(path: Path) -> ParsedDoc:
    import pymupdf

    with pymupdf.open(path) as pdf:
        meta_title = (pdf.metadata or {}).get("title") or None
        pages = pdf_pages_markdown(pdf)
    return parse_markdown("\n\n".join(pages), title=meta_title or path.stem)


def parse_file(path: Path) -> ParsedDoc:
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"unsupported file type '{suffix}' ({path.name})")
    if suffix == ".pdf":
        return _parse_pdf(path)
    return parse_markdown(path.read_text(encoding="utf-8-sig"), fallback_title=path.stem)
