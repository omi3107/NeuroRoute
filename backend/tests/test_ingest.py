"""Ingestion into the Docker Postgres + pgvector (D31) with the fake embedder (D25, D30)."""

import json
from pathlib import Path

import asyncpg
import pymupdf
import pytest

from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.rag.ingest import ingest_folder, main

APP = "venturexr_tutor"  # one internal label for all tests

LESSON = """---
title: Phonics Lesson 1
license: CC BY 4.0
source_url: https://example.org/phonics
date: 2026-11-30
sample: true
---

# Phonics Lesson 1

Short vowels make the first sounds children learn.

## Blending

{blending}
"""


def _blending_text() -> str:
    # ~1100 tokens: several children under one parent (< 1500-token parent cap)
    return "\n\n".join(
        f"Step {i}: say each sound, then blend c-a-t into cat and d-o-g into dog. " * 6
        for i in range(8)
    )


def _write_kb(folder: Path) -> None:
    (folder / "lessons").mkdir(parents=True)
    (folder / "lessons" / "phonics-1.md").write_text(
        LESSON.format(blending=_blending_text()), encoding="utf-8"
    )
    (folder / "numbers.txt").write_text("Counting to ten uses fingers and beads.", encoding="utf-8")
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 100), "Headset Battery", fontsize=20)
    page.insert_text((72, 140), "Charge the headset for two hours before first use.", fontsize=11)
    pdf.save(folder / "device.pdf")


@pytest.fixture
async def conn(db_url):
    c = await asyncpg.connect(db_url)
    await c.execute("DELETE FROM documents WHERE app_id = $1", APP)
    yield c
    await c.close()


async def _docs(conn):
    return await conn.fetch("SELECT * FROM documents WHERE app_id = $1 ORDER BY source", APP)


async def _chunks(conn, source: str):
    return await conn.fetch(
        """SELECT c.* FROM chunks c JOIN documents d ON d.id = c.document_id
           WHERE d.app_id = $1 AND d.source = $2 ORDER BY (c.metadata->>'position')::int""",
        APP,
        source,
    )


async def test_ingest_creates_documents_with_parents_and_children(conn, tmp_path):
    _write_kb(tmp_path)
    report = await ingest_folder(conn, FakeEmbedder("fake", dim=768), APP, tmp_path)

    assert report.skipped == []
    docs = await _docs(conn)
    assert [d["source"] for d in docs] == ["device.pdf", "lessons/phonics-1.md", "numbers.txt"]
    lesson = docs[1]
    assert lesson["title"] == "Phonics Lesson 1"
    assert lesson["license"] == "CC BY 4.0"
    assert json.loads(lesson["metadata"])["source_url"] == "https://example.org/phonics"

    rows = await _chunks(conn, "lessons/phonics-1.md")
    parents = [r for r in rows if r["parent_id"] is None]
    children = [r for r in rows if r["parent_id"] is not None]
    meta = [json.loads(p["metadata"]) for p in parents]
    assert [m["section"] for m in meta] == ["Phonics Lesson 1", "Phonics Lesson 1 > Blending"]
    assert all(p["embedding"] is None for p in parents)  # parents are read, not searched

    blending_id = parents[1]["id"]
    blending_kids = [c for c in children if c["parent_id"] == blending_id]
    assert len(blending_kids) >= 3
    assert all(c["embedding"] is not None for c in children)
    child_meta = json.loads(blending_kids[0]["metadata"])
    assert child_meta == {
        "kind": "child",
        "source": "lessons/phonics-1.md",
        "section": "Phonics Lesson 1 > Blending",
        "app": APP,
        "date": "2026-11-30",
        "sample": True,
        "title": "Phonics Lesson 1",
        "position": 3,  # reading order: P1=0, its child=1, P2=2, this=3
    }
    assert report.documents == 3
    assert report.children == len(
        await conn.fetch("SELECT 1 FROM chunks WHERE app_id = $1 AND parent_id IS NOT NULL", APP)
    )


async def test_sample_flag_and_file_date_are_defaults(conn, tmp_path):
    _write_kb(tmp_path)
    await ingest_folder(conn, FakeEmbedder("fake", dim=768), APP, tmp_path, sample=False)
    [numbers] = [d for d in await _docs(conn) if d["source"] == "numbers.txt"]
    meta = json.loads((await _chunks(conn, "numbers.txt"))[0]["metadata"])
    assert meta["sample"] is False
    assert len(meta["date"]) == 10  # file's modified date, YYYY-MM-DD
    assert numbers["title"] == "numbers"

    await ingest_folder(conn, FakeEmbedder("fake", dim=768), APP, tmp_path, sample=True)
    meta = json.loads((await _chunks(conn, "numbers.txt"))[0]["metadata"])
    assert meta["sample"] is True


async def test_reingest_replaces_instead_of_duplicating(conn, tmp_path):
    _write_kb(tmp_path)
    embedder = FakeEmbedder("fake", dim=768)
    await ingest_folder(conn, embedder, APP, tmp_path)
    before = await conn.fetchval("SELECT count(*) FROM chunks WHERE app_id = $1", APP)

    await ingest_folder(conn, embedder, APP, tmp_path)
    assert len(await _docs(conn)) == 3
    assert await conn.fetchval("SELECT count(*) FROM chunks WHERE app_id = $1", APP) == before

    (tmp_path / "numbers.txt").write_text("Counting to twenty uses an abacus.", encoding="utf-8")
    await ingest_folder(conn, embedder, APP, tmp_path)
    texts = [r["content"] for r in await _chunks(conn, "numbers.txt")]
    assert all("abacus" in t for t in texts)
    assert len(await _docs(conn)) == 3


async def test_children_are_searchable_by_meaning_and_keyword(conn, tmp_path):
    _write_kb(tmp_path)
    embedder = FakeEmbedder("fake", dim=768)
    await ingest_folder(conn, embedder, APP, tmp_path)
    q = await embedder.embed_query("how long to charge the headset battery")
    best = await conn.fetchval(
        """SELECT content FROM chunks WHERE app_id = $1 AND embedding IS NOT NULL
           ORDER BY embedding <=> $2::vector LIMIT 1""",
        APP,
        "[" + ",".join(map(str, q)) + "]",
    )
    assert "two hours" in best
    hits = await conn.fetchval(
        "SELECT count(*) FROM chunks WHERE app_id = $1"
        " AND tsv @@ plainto_tsquery('english', 'abacus beads')",
        APP,
    )
    assert hits == 0  # 'abacus' is absent: AND query finds nothing
    hits = await conn.fetchval(
        "SELECT count(*) FROM chunks WHERE app_id = $1"
        " AND tsv @@ plainto_tsquery('english', 'beads')",
        APP,
    )
    assert hits >= 1


async def test_children_are_embedded_with_their_section_as_title(conn, tmp_path):
    (tmp_path / "a.md").write_text("# Guide\n\n## Battery\n\nCharge it.", encoding="utf-8")
    embedder = FakeEmbedder("fake", dim=768)
    await ingest_folder(conn, embedder, APP, tmp_path)
    assert embedder.calls == [["title: Guide > Battery | text: Charge it."]]


async def test_bad_and_empty_files_are_skipped_others_still_load(conn, tmp_path):
    (tmp_path / "good.md").write_text("# Good\n\ntext", encoding="utf-8")
    (tmp_path / "empty.txt").write_text("   \n", encoding="utf-8")
    (tmp_path / "broken.pdf").write_bytes(b"not a pdf")
    (tmp_path / "image.png").write_bytes(b"\x89PNG")  # not a document type: ignored
    report = await ingest_folder(conn, FakeEmbedder("fake", dim=768), APP, tmp_path)
    assert [d["source"] for d in await _docs(conn)] == ["good.md"]
    assert sorted(s for s, _ in report.skipped) == ["broken.pdf", "empty.txt"]


async def test_embedding_failure_leaves_previous_version_in_place(conn, tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nfirst version", encoding="utf-8")
    await ingest_folder(conn, FakeEmbedder("fake", dim=768), APP, tmp_path)
    (tmp_path / "a.md").write_text("# A\n\nsecond version", encoding="utf-8")
    with pytest.raises(RateLimited):
        await ingest_folder(conn, FakeEmbedder("fake", dim=768, fail_on_call=1), APP, tmp_path)
    [row] = [r for r in await _chunks(conn, "a.md") if r["parent_id"] is not None]
    assert "first version" in row["content"]


def test_cli_rejects_unknown_app(tmp_path):
    with pytest.raises(SystemExit, match="unknown app"):
        main(["--app", "nope", str(tmp_path)])


def test_cli_rejects_missing_folder(tmp_path):
    with pytest.raises(SystemExit, match="not a folder"):
        main(["--app", APP, str(tmp_path / "missing")])
