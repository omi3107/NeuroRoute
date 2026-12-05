"""Sample knowledge base (T-03.07, D12, D26): every file labelled sample with source
+ licence; all three apps load and are searchable. Fake embedder (D25), Docker DB (D31)."""

import asyncpg
import pytest

from neuroroute.config import RagConfig
from neuroroute.db.pool import Database
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.rag.ingest import SAMPLE_KB, ingest_folder, kb_folders, main
from neuroroute.rag.parsing import SUPPORTED, parse_file
from neuroroute.rag.retriever import Retriever

FILES = sorted(p for p in SAMPLE_KB.rglob("*") if p.suffix in SUPPORTED and p.parent != SAMPLE_KB)


def test_every_app_has_a_folder(config):
    assert [app for app, _ in kb_folders(SAMPLE_KB, config.apps)] == list(config.apps)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(SAMPLE_KB).as_posix())
def test_every_file_has_source_licence_and_sample_label(path):
    meta = parse_file(path).meta
    assert meta.get("source") and meta.get("license")
    assert meta.get("sample") is True


def test_sources_list_names_every_file():
    listing = (SAMPLE_KB / "SOURCES.md").read_text(encoding="utf-8")
    assert all(p.name in listing for p in FILES)


QUESTIONS = {
    "venturexr_tutor": ("blend c-a-t into cat", "phonics-lesson-1.md"),
    "ar_assistant": ("what does error ER-502 mean", "device-guide.md"),
    "support_bot": ("refund if I cancel the batch", "training-program-faq.md"),
}


async def test_all_three_apps_load_and_are_searchable(db_url, config):
    emb = FakeEmbedder("fake", dim=config.embedding.dim)
    conn = await asyncpg.connect(db_url)
    try:
        await conn.execute("DELETE FROM documents WHERE app_id = ANY($1)", list(config.apps))
        for app, folder in kb_folders(SAMPLE_KB, config.apps):
            report = await ingest_folder(conn, emb, app, folder)
            assert report.documents >= 2 and not report.skipped
    finally:
        await conn.close()

    db = Database(db_url)
    await db.open()
    try:
        retriever = Retriever(db, emb, RagConfig())
        for app, (question, source) in QUESTIONS.items():
            result = await retriever.search(app, question)
            assert source in [s["source"] for s in result.sources], app
    finally:
        await db.close()


def test_cli_needs_app_and_folder_or_all():
    with pytest.raises(SystemExit, match="--all"):
        main([])
