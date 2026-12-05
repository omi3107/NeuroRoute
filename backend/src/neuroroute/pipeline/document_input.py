"""Document cleaner (T-04.02, SPEC-04 story 11): base64 file -> Markdown text.

- Type: from the file name (.pdf / .docx / .txt / .md), and the bytes must match
  (PDF = `%PDF`, DOCX = a zip). Anything else -> 422.
- Limits (D18): size `limits.document_mb` checked on the base64 text before
  decoding; PDF pages `limits.document_pages`; text `limits.document_tokens` -> 413.
- Text is read locally: PDF via PyMuPDF4LLM (same reader as RAG ingestion),
  DOCX via python-docx (headings -> `#`, tables -> Markdown rows), TXT/MD as UTF-8.
- PII is masked like the text input, so models only see masked text.
- `is_scanned`: most PDF pages have no text layer. Pages with (almost) no text are
  rendered to PNG (`scan_pages`, max `limits.ocr_pages`, else 413); doc_read sends
  them to the vision model for OCR and calls `with_ocr_text` (T-04.03).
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
OCR_DPI = 150  # render size for scanned pages; long side capped at OCR_MAX_SIDE
OCR_MAX_SIDE = 1536
_DATA_URL = re.compile(r"^data:[\w/+.-]*;base64,", re.IGNORECASE)
_HEADING_STYLE = re.compile(r"^Heading (\d)$")


@dataclass(frozen=True)
class CleanDocument:
    text: str  # whole document as (masked) Markdown
    parsed: ParsedDoc  # sections, for chunking into the temporary index
    meta: DocMeta
    # Scanned PDFs only: masked Markdown per page ("" for pages still to OCR) and
    # (page number, PNG bytes) for the pages the vision model must read.
    page_texts: tuple[str, ...] = ()
    scan_pages: tuple[tuple[int, bytes], ...] = ()

    @property
    def needs_ocr(self) -> bool:
        return bool(self.scan_pages)


def with_ocr_text(doc: CleanDocument, ocr: dict[int, str]) -> CleanDocument:
    """Fill the scanned pages with the vision model's text (page number -> text);
    returns a normal, fully masked document. Pages OCR did not return stay empty."""
    from neuroroute.pipeline.normalizer import mask_pii

    pages = list(doc.page_texts)
    has_pii = doc.meta.has_pii
    for n, text in ocr.items():
        masked, pii = mask_pii(text.replace("\x00", "").strip())
        pages[n - 1] = masked
        has_pii = has_pii or pii
    text = "\n\n".join(p for p in pages if p.strip())
    title = doc.parsed.title
    return CleanDocument(
        text=text,
        parsed=parse_markdown(text or title, fallback_title=title),
        meta=doc.meta.model_copy(update={"doc_tokens": count_tokens(text), "has_pii": has_pii}),
    )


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
    page_texts: list[str] = []
    scan_pages: list[tuple[int, bytes]] = []
    if kind == "pdf":
        page_texts, scan_pages = _pdf(raw, limits)
        pages, scanned = len(page_texts), len(scan_pages) * 2 > len(page_texts)
        text = "\n\n".join(page_texts)
    elif kind == "docx":
        text = _docx(raw)
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise InputError("text document is not UTF-8") from None
    text = text.replace("\x00", "").strip()
    if not text and not scan_pages:
        raise InputError("document has no text")
    tokens = count_tokens(text)
    if tokens > limits.document_tokens:
        raise InputError(
            f"document too long: {tokens} tokens (max {limits.document_tokens})", status_code=413
        )
    masked, has_pii = mask_pii(text)
    stem = name.rsplit(".", 1)[0] or name
    masked_pages = tuple(mask_pii(p)[0] for p in page_texts) if scan_pages else ()
    return CleanDocument(
        text=masked,
        parsed=parse_markdown(masked or stem, fallback_title=stem),
        page_texts=masked_pages,
        scan_pages=tuple(scan_pages),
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


def _pdf(raw: bytes, limits: Limits) -> tuple[list[str], list[tuple[int, bytes]]]:
    """Markdown per page ("" for text-less pages) and PNGs of the text-less pages."""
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
        if pages > limits.document_pages:
            raise InputError(
                f"PDF has {pages} pages (max {limits.document_pages})", status_code=413
            )
        empty = [len(page.get_text().strip()) < MIN_PAGE_CHARS for page in pdf]
        if sum(empty) > limits.ocr_pages:
            raise InputError(
                f"PDF has {sum(empty)} scanned pages (max {limits.ocr_pages})", status_code=413
            )
        texts = pdf_pages_markdown(pdf) if not all(empty) else [""] * pages
        texts = [("" if e else t) for t, e in zip(texts, empty, strict=True)]
        scans = [(i + 1, _render(pdf[i])) for i, e in enumerate(empty) if e]
    return texts, scans


def _render(page) -> bytes:
    import pymupdf

    zoom = min(OCR_DPI / 72, OCR_MAX_SIDE / max(page.rect.width, page.rect.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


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
