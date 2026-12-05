"""Document cleaner (T-04.02, SPEC-04 story 11): base64 file -> Markdown text.

- Type: from the file name (.pdf / .docx / .txt / .md), and the bytes must match
  (PDF = `%PDF`, DOCX = a zip). Anything else -> 422.
- Limits (D18): size `limits.document_mb` checked on the base64 text before
  decoding; PDF pages `limits.document_pages`; text `limits.document_tokens` -> 413.
- Text is read locally: PDF via PyMuPDF4LLM (same reader as RAG ingestion),
  DOCX via python-docx (headings -> `#`, tables -> Markdown rows), TXT/MD as UTF-8.
- PII is masked like the text input, so models only see masked text.
- `is_scanned`: most PDF pages have no text layer. A PDF with no text at all is
  refused for now (scanned PDFs via vision: T-04.03).
"""

import base64
import binascii
import io
import re
import zipfile
from dataclasses import dataclass

from neuroroute.config import Limits
from neuroroute.pipeline.errors import InputError
from neuroroute.pipeline.types import DocMeta, DocumentIn
from neuroroute.rag.chunking import count_tokens
from neuroroute.rag.parsing import ParsedDoc, parse_markdown, pdf_pages_markdown

TYPES = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".md": "md", ".markdown": "md"}
MIN_PAGE_CHARS = 20  # a PDF page with less text than this counts as "no text layer"
_DATA_URL = re.compile(r"^data:[\w/+.-]*;base64,", re.IGNORECASE)
_HEADING_STYLE = re.compile(r"^Heading (\d)$")


@dataclass(frozen=True)
class CleanDocument:
    text: str  # whole document as (masked) Markdown
    parsed: ParsedDoc  # sections, for chunking into the temporary index
    meta: DocMeta


def clean_document(doc: DocumentIn, *, limits: Limits) -> CleanDocument:
    from neuroroute.pipeline.normalizer import mask_pii  # local: normalizer imports this

    name = doc.filename.strip().replace("\\", "/").rsplit("/", 1)[-1]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    kind = TYPES.get(ext)
    if kind is None:
        raise InputError(f"document type '{ext or name}' not allowed (use PDF, DOCX, TXT or MD)")
    raw = _decode(doc.data, limits.document_mb)

    pages: int | None = None
    scanned = False
    if kind == "pdf":
        text, pages, scanned = _pdf(raw, limits.document_pages)
    elif kind == "docx":
        text = _docx(raw)
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise InputError("text document is not UTF-8") from None
    text = text.replace("\x00", "").strip()
    if not text:
        raise InputError("document has no text")
    tokens = count_tokens(text)
    if tokens > limits.document_tokens:
        raise InputError(
            f"document too long: {tokens} tokens (max {limits.document_tokens})", status_code=413
        )
    masked, has_pii = mask_pii(text)
    stem = name.rsplit(".", 1)[0] or name
    return CleanDocument(
        text=masked,
        parsed=parse_markdown(masked, fallback_title=stem),
        meta=DocMeta(
            filename=name,
            type=kind,
            bytes=len(raw),
            pages=pages,
            is_scanned=scanned,
            doc_tokens=tokens,
            has_pii=has_pii,
        ),
    )


def _decode(data: str, max_mb: float) -> bytes:
    data = _DATA_URL.sub("", data.strip(), count=1)
    max_bytes = int(max_mb * 1024 * 1024)
    if len(data) > max_bytes * 4 // 3 + 4:
        raise InputError(f"document too large (max {max_mb:g} MB)", status_code=413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise InputError("document is not valid base64") from None
    if not raw:
        raise InputError("document is empty")
    if len(raw) > max_bytes:
        raise InputError(f"document too large (max {max_mb:g} MB)", status_code=413)
    return raw


def _pdf(raw: bytes, max_pages: int) -> tuple[str, int, bool]:
    import pymupdf

    if not raw.startswith(b"%PDF"):
        raise InputError("file is not a PDF")
    try:
        pdf = pymupdf.open(stream=raw, filetype="pdf")
    except Exception:  # noqa: BLE001 - any parser failure = bad file
        raise InputError("PDF could not be read") from None
    with pdf:
        if pdf.needs_pass:
            raise InputError("PDF is password-protected")
        pages = pdf.page_count
        if pages > max_pages:
            raise InputError(f"PDF has {pages} pages (max {max_pages})", status_code=413)
        empty = sum(len(page.get_text().strip()) < MIN_PAGE_CHARS for page in pdf)
        scanned = empty * 2 > pages
        text = "\n\n".join(pdf_pages_markdown(pdf)) if empty < pages else ""
    if not text.strip():
        raise InputError("scanned PDF (no text layer) is not supported yet")
    return text, pages, scanned


def _docx(raw: bytes) -> str:
    from docx import Document
    from docx.table import Table

    if not zipfile.is_zipfile(io.BytesIO(raw)):
        raise InputError("file is not a DOCX")
    try:
        doc = Document(io.BytesIO(raw))
    except Exception:  # noqa: BLE001 - any parser failure = bad file
        raise InputError("DOCX could not be read") from None
    blocks: list[str] = []
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            rows = [
                "| " + " | ".join(c.text.strip().replace("|", "/") for c in r.cells) + " |"
                for r in item.rows
            ]
            if rows:
                ncols = len(item.rows[0].cells)
                rows.insert(1, "|" + " --- |" * ncols)
                blocks.append("\n".join(rows))
            continue
        text = item.text.strip()
        if not text:
            continue
        style = item.style.name if item.style is not None else ""
        if style == "Title":
            blocks.append(f"# {text}")
        elif m := _HEADING_STYLE.match(style):
            blocks.append(f"{'#' * min(int(m.group(1)), 6)} {text}")
        else:
            blocks.append(text)
    return "\n\n".join(blocks)
