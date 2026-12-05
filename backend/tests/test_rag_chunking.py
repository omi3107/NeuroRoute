"""Parsing (MD / TXT / PDF) and parent–child chunking (T-03.01). Pure: no DB, no network."""

import pymupdf
import pytest

from neuroroute.rag.chunking import chunk_document, count_tokens
from neuroroute.rag.parsing import parse_file, parse_markdown

LESSON = """---
title: Phonics Lesson 1
license: CC BY 4.0
source_url: https://example.org/phonics
date: 2026-11-30
sample: true
---

# Phonics Lesson 1

Intro paragraph about letter sounds.

## Short vowels

The letter a says /a/ as in apple.

- apple
- ant
- axe

## Blending

| word | sounds |
|------|--------|
| cat  | c-a-t  |
| dog  | d-o-g  |

```
c + a + t = cat
```
"""


def test_markdown_front_matter_becomes_document_metadata():
    doc = parse_markdown(LESSON)
    assert doc.title == "Phonics Lesson 1"
    assert doc.meta == {
        "license": "CC BY 4.0",
        "source_url": "https://example.org/phonics",
        "date": "2026-11-30",
        "sample": True,
    }


def test_markdown_sections_follow_headings_and_keep_lists_and_tables_whole():
    doc = parse_markdown(LESSON)
    assert [s.path for s in doc.sections] == [
        ["Phonics Lesson 1"],
        ["Phonics Lesson 1", "Short vowels"],
        ["Phonics Lesson 1", "Blending"],
    ]
    vowels = doc.sections[1].blocks
    assert vowels == ["The letter a says /a/ as in apple.", "- apple\n- ant\n- axe"]
    blending = doc.sections[2].blocks
    assert blending[0].splitlines()[0] == "| word | sounds |"
    assert len(blending[0].splitlines()) == 4  # table kept as one block
    assert blending[1] == "```\nc + a + t = cat\n```"


def test_heading_only_sections_are_dropped_but_stay_in_the_path():
    doc = parse_markdown("# Guide\n\n## Battery\n\n### Charging\n\nPlug in the cable.\n")
    assert [s.path for s in doc.sections] == [["Guide", "Battery", "Charging"]]


def test_hashes_inside_code_fences_are_not_headings():
    doc = parse_markdown("# Code\n\n```\n# not a heading\nx = 1\n```\n")
    assert len(doc.sections) == 1
    assert doc.sections[0].blocks == ["```\n# not a heading\nx = 1\n```"]


def test_text_without_headings_is_one_section_titled_by_fallback():
    doc = parse_markdown("Just some text.\n\nAnother paragraph.", fallback_title="notes")
    assert doc.title == "notes"
    assert [s.path for s in doc.sections] == [["notes"]]
    assert doc.sections[0].blocks == ["Just some text.", "Another paragraph."]


def test_small_section_gives_one_parent_with_one_child():
    parents = chunk_document(parse_markdown(LESSON))
    assert [p.section for p in parents] == [
        "Phonics Lesson 1",
        "Phonics Lesson 1 > Short vowels",
        "Phonics Lesson 1 > Blending",
    ]
    vowels = parents[1]
    assert vowels.content.startswith("## Short vowels\n\nThe letter a says")
    assert vowels.children == ["The letter a says /a/ as in apple.\n\n- apple\n- ant\n- axe"]


def _paragraphs(n: int, words: int = 60) -> str:
    return "\n\n".join(" ".join(f"p{i}w{j}" for j in range(words)) for i in range(n))


def test_long_section_splits_into_sized_children_with_overlap():
    doc = parse_markdown("# Big\n\n" + _paragraphs(30))  # ~30 * 60 words
    [parent] = chunk_document(
        doc, child_max_tokens=500, overlap_tokens=50, parent_max_tokens=10_000
    )
    kids = parent.children
    assert len(kids) >= 3
    assert all(count_tokens(c) <= 500 for c in kids)
    assert all(count_tokens(c) >= 300 for c in kids[:-1])  # only the last may be short
    for prev, nxt in zip(kids, kids[1:], strict=False):
        assert prev.split()[-1] in nxt.split()[:80]  # tail of one child opens the next
    # every word of the section appears in some child
    words = {w for c in kids for w in c.split()}
    assert {f"p{i}w{j}" for i in range(30) for j in range(60)} <= words


def test_one_huge_block_is_split_by_words():
    doc = parse_markdown("# Wall\n\n" + " ".join(f"w{i}" for i in range(3000)))
    [parent] = chunk_document(
        doc, child_max_tokens=500, overlap_tokens=50, parent_max_tokens=10_000
    )
    assert len(parent.children) >= 4
    assert all(count_tokens(c) <= 500 for c in parent.children)


def test_huge_section_is_split_into_several_parents():
    doc = parse_markdown("# Long chapter\n\n" + _paragraphs(60))
    parents = chunk_document(doc, parent_max_tokens=1500)
    assert len(parents) >= 3
    assert all(p.section == "Long chapter" for p in parents)
    assert all(count_tokens(p.content) <= 1500 + 20 for p in parents)  # + heading line


def test_count_tokens_uses_a_real_bpe_tokenizer():
    assert count_tokens("") == 0
    assert count_tokens("Charge the headset for two hours.") == 7  # o200k_base
    assert count_tokens("<|endoftext|>") > 1  # special-token text is plain text


def test_count_tokens_falls_back_to_chars_when_tokenizer_unavailable(monkeypatch):
    from neuroroute.rag import chunking

    monkeypatch.setattr(chunking, "_encoder", lambda: None)
    assert chunking.count_tokens("abcd" * 100) == 100


# --- files ---


def test_parse_file_reads_md_and_txt(tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nalpha", encoding="utf-8")
    (tmp_path / "b.txt").write_text("plain text only", encoding="utf-8")
    assert parse_file(tmp_path / "a.md").sections[0].blocks == ["alpha"]
    b = parse_file(tmp_path / "b.txt")
    assert b.title == "b"
    assert b.sections[0].blocks == ["plain text only"]


def test_parse_file_rejects_unknown_types(tmp_path):
    p = tmp_path / "x.docx"
    p.write_bytes(b"PK")
    with pytest.raises(ValueError, match="unsupported"):
        parse_file(p)


def _pdf(path, pages: int = 3):
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 40), "ACME Device Guide - Confidential", fontsize=9)
        page.insert_text((72, 100), f"Chapter {n} Setup", fontsize=20)
        y = 140
        for i in range(4):
            page.insert_text((72, y), f"Line {i} of chapter {n}: charge the headset.", fontsize=11)
            y += 16
        page.insert_text((300, 800), f"Page {n}", fontsize=9)
    doc.save(path)


def test_pdf_keeps_headings_and_drops_running_headers_and_page_numbers(tmp_path):
    path = tmp_path / "guide.pdf"
    _pdf(path)
    doc = parse_file(path)
    assert [s.path[-1] for s in doc.sections] == [
        "Chapter 1 Setup",
        "Chapter 2 Setup",
        "Chapter 3 Setup",
    ]
    text = "\n".join(b for s in doc.sections for b in s.blocks)
    assert "charge the headset" in text
    assert "Confidential" not in text
    assert "Page 2" not in text
