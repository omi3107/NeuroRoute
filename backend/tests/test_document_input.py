"""Per-stage tests for the document cleaner (T-04.02): PDF / DOCX / TXT / MD text
extraction, flags, type / size / page limits. Fixture files are built in memory."""

import base64
import io

import pymupdf
import pytest
from docx import Document

from neuroroute.pipeline.document_input import clean_document
from neuroroute.pipeline.errors import InputError
from neuroroute.pipeline.types import DocumentIn


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def make_pdf(pages: list[str]) -> bytes:
    pdf = pymupdf.open()
    for text in pages:
        page = pdf.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11)
    data = pdf.tobytes()
    pdf.close()
    return data


def make_docx(heading: str, paras: list[str]) -> bytes:
    d = Document()
    d.add_heading(heading, level=1)
    for p in paras:
        d.add_paragraph(p)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Plan", "Price"
    t.cell(1, 0).text, t.cell(1, 1).text = "Basic", "Rs 499"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _clean(data: bytes, filename: str, config, **limits):
    lim = config.limits.model_copy(update=limits) if limits else config.limits
    return clean_document(DocumentIn(data=_b64(data), filename=filename), limits=lim)


def test_pdf_text_pages_and_flags(config):
    out = _clean(make_pdf(["Refund policy: 7 days.", "Contact support any day."]), "p.pdf", config)
    assert "Refund policy" in out.text and "Contact support" in out.text
    assert out.meta.type == "pdf" and out.meta.pages == 2
    assert out.meta.is_scanned is False
    assert out.meta.doc_tokens > 0
    assert out.parsed.sections


def test_docx_headings_paragraphs_and_tables(config):
    out = _clean(make_docx("Plans", ["We have two plans."]), "plans.docx", config)
    assert "# Plans" in out.text
    assert "We have two plans." in out.text
    assert "| Basic | Rs 499 |" in out.text
    assert out.meta.type == "docx" and out.meta.pages is None


@pytest.mark.parametrize("name", ["notes.txt", "notes.md"])
def test_txt_and_md(config, name):
    out = _clean(b"# Notes\n\nLesson 3 teaches blends.", name, config)
    assert "Lesson 3 teaches blends." in out.text


def test_pii_in_document_is_masked(config):
    out = _clean(b"Call Ravi on 9876543210 or ravi@example.com.", "a.txt", config)
    assert "9876543210" not in out.text and "[PHONE]" in out.text and "[EMAIL]" in out.text
    assert out.meta.has_pii


@pytest.mark.parametrize(
    ("data", "name"),
    [
        (b"hello", "x.exe"),  # extension not allowed
        (b"not a pdf", "fake.pdf"),  # bytes don't match the type
        (b"not a zip", "fake.docx"),
        (b"\xff\xfe\x00bad", "bin.txt"),  # not UTF-8 text
        (b"   ", "empty.txt"),  # no text
    ],
)
def test_wrong_or_empty_document_is_422(config, data, name):
    with pytest.raises(InputError) as e:
        _clean(data, name, config)
    assert e.value.status_code == 422


def test_bad_base64_is_422(config):
    with pytest.raises(InputError):
        clean_document(DocumentIn(data="%%%", filename="a.txt"), limits=config.limits)


def test_too_many_pages_is_413(config):
    with pytest.raises(InputError) as e:
        _clean(make_pdf(["a"] * 4), "long.pdf", config, document_pages=3)
    assert e.value.status_code == 413 and "pages" in str(e.value)


def test_too_big_is_413(config):
    with pytest.raises(InputError) as e:
        _clean(b"a " * 400_000, "big.txt", config, document_mb=0.5)
    assert e.value.status_code == 413


def test_too_many_tokens_is_413(config):
    with pytest.raises(InputError) as e:
        _clean(("word " * 5000).encode(), "long.txt", config, document_tokens=1000)
    assert e.value.status_code == 413 and "tokens" in str(e.value)


# --- scanned PDFs (T-04.03): text-less pages become images for vision OCR ------


def test_scanned_pdf_pages_become_images_for_ocr(config):
    out = _clean(make_pdf(["", ""]), "scan.pdf", config)
    assert out.meta.is_scanned is True and out.meta.pages == 2
    assert [p for p, _ in out.scan_pages] == [1, 2]
    assert all(img.startswith(b"\x89PNG") for _, img in out.scan_pages)
    assert out.needs_ocr


def test_mixed_pdf_only_empty_pages_go_to_ocr(config):
    out = _clean(make_pdf(["Refund policy: 7 days.", ""]), "mix.pdf", config)
    assert [p for p, _ in out.scan_pages] == [2]
    assert "Refund policy" in out.page_texts[0]


def test_too_many_scanned_pages_is_413(config):
    with pytest.raises(InputError) as e:
        _clean(make_pdf([""] * 4), "scan.pdf", config, ocr_pages=3)
    assert e.value.status_code == 413 and "scanned" in str(e.value)


def test_with_ocr_text_builds_masked_document(config):
    from neuroroute.pipeline.document_input import with_ocr_text

    doc = _clean(make_pdf(["Refund policy: 7 days.", ""]), "mix.pdf", config)
    done = with_ocr_text(doc, {2: "Call 9876543210 for help."})
    assert not done.needs_ocr
    assert "Refund policy" in done.text and "[PHONE]" in done.text
    assert done.meta.doc_tokens > 0 and done.meta.has_pii and done.parsed.sections
