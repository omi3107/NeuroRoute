"""Hybrid search (vector + full-text, fused with RRF in SQL) on the Docker DB (D31),
fake embedder (D25, D30). Corpus is loaded with the real ingestion code."""

from pathlib import Path

import asyncpg
import pytest

from neuroroute.config import RagConfig
from neuroroute.db.pool import Database
from neuroroute.providers.base import ProviderError
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.rag.ingest import ingest_folder
from neuroroute.rag.retriever import Retriever

APP = "venturexr_tutor"  # one internal label; OTHER exists only to prove the filter
OTHER = "support_bot"

TUTOR_DOCS = {
    "phonics.md": """---
title: Phonics Lesson 1
source_url: https://example.org/phonics-1
---
# Phonics Lesson 1

## Short vowels

The letter a says /a/ as in apple. Children tap the sound and say it aloud.

## Blending

Blend c-a-t into cat by saying each sound, then sliding them together.
""",
    "numbers.md": """# Counting

## Counting to ten

Use fingers and beads to count to ten. Worksheet code QX-7731 has the bead activity.
""",
}
SUPPORT_DOCS = {
    "refunds.md": """# Refund policy

## How to get a refund

Refunds for the training program are paid within 14 days. Blending sounds is not covered.
""",
}


def _write(folder: Path, docs: dict[str, str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in docs.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def embedder(config):
    return FakeEmbedder("fake", dim=config.embedding.dim)


@pytest.fixture
async def db(db_url, tmp_path, embedder):
    conn = await asyncpg.connect(db_url)
    try:
        await conn.execute("DELETE FROM documents WHERE app_id = ANY($1)", [APP, OTHER])
        await ingest_folder(conn, embedder, APP, _write(tmp_path / "tutor", TUTOR_DOCS))
        await ingest_folder(conn, embedder, OTHER, _write(tmp_path / "support", SUPPORT_DOCS))
    finally:
        await conn.close()
    database = Database(db_url)
    await database.open()
    yield database
    await database.close()


def _retriever(db, embedder, **kw) -> Retriever:
    return Retriever(db, embedder, RagConfig(**kw))


async def test_meaning_question_finds_the_right_section_with_its_parent(db, embedder):
    result = await _retriever(db, embedder).search(APP, "how do I blend c-a-t into cat?")
    top = result.sources[0]
    assert top["n"] == 1
    assert top["kind"] == "doc"
    assert top["title"] == "Phonics Lesson 1"
    assert top["section"] == "Phonics Lesson 1 > Blending"
    assert top["source"] == "phonics.md"
    assert top["url"] == "https://example.org/phonics-1"
    assert top["text"].startswith("## Blending")  # the parent section, for the model
    assert "slid" in top["snippet"]
    assert top["chunk_id"] and top["parent_id"]  # citation -> stored chunks


async def test_app_filter_never_returns_another_apps_chunks(db, embedder):
    # "blending" + "refund" words exist in the support bot's doc too
    result = await _retriever(db, embedder).search(APP, "refund for blending sounds")
    assert result.hits
    assert {h.app_id for h in result.hits} == {APP}
    assert all(s["source"] != "refunds.md" for s in result.sources)
    other = await _retriever(db, embedder).search(OTHER, "refund for blending sounds")
    assert {s["source"] for s in other.sources} == {"refunds.md"}


async def test_exact_code_is_found_by_the_keyword_side(db, embedder):
    result = await _retriever(db, embedder).search(APP, "QX-7731")
    hit = result.hits[0]
    assert "QX-7731" in hit.content
    assert hit.keyword_rank == 1


async def test_rrf_rewards_chunks_found_by_both_searches(db, embedder):
    result = await _retriever(db, embedder).search(APP, "count to ten with beads")
    both = [h for h in result.hits if h.vector_rank and h.keyword_rank]
    assert both, "expected at least one chunk ranked by both sides"
    top = result.hits[0]
    assert top.vector_rank and top.keyword_rank
    k = 60
    assert top.score == pytest.approx(1 / (k + top.vector_rank) + 1 / (k + top.keyword_rank))
    scores = [h.score for h in result.hits]
    assert scores == sorted(scores, reverse=True)


async def test_sources_are_one_per_parent_and_capped(db, embedder):
    result = await _retriever(db, embedder, max_sources=2).search(APP, "letter sounds apple cat")
    assert len(result.sources) <= 2
    parents = [s["parent_id"] for s in result.sources]
    assert len(parents) == len(set(parents))
    assert [s["n"] for s in result.sources] == list(range(1, len(result.sources) + 1))


async def test_unknown_app_finds_nothing(db, embedder):
    result = await _retriever(db, embedder).search("ar_assistant", "blend cat")
    assert result.hits == [] and result.sources == []


async def test_database_down_is_a_provider_error(embedder):
    from tests.conftest import DOWN_DB_URL

    with pytest.raises(ProviderError, match="database"):
        await _retriever(Database(DOWN_DB_URL), embedder).search(APP, "blend")


async def test_reranker_reorders_hits_and_is_recorded(db, embedder):
    from neuroroute.providers.fakes import FakeReranker
    from neuroroute.rag.rerank import FallbackReranker

    plain = await _retriever(db, embedder).search(APP, "letter sounds apple cat")
    n = len(plain.hits)
    # main scores the last RRF hit highest
    main = FakeReranker([[float(i) for i in range(n)]])
    rr = FallbackReranker(main, FakeReranker(), timeout_s=1)
    result = await Retriever(db, embedder, RagConfig(), rr).search(APP, "letter sounds apple cat")
    assert result.hits[0].chunk_id == plain.hits[-1].chunk_id
    assert result.sources[0]["chunk_id"] == plain.hits[-1].chunk_id
    assert result.sources[0]["rerank_score"] == n - 1
    assert result.rerank["used"] == "fake" and result.rerank["ms"] >= 0


async def test_rerank_off_in_config_keeps_rrf_order(db, embedder):
    from neuroroute.providers.fakes import FakeReranker
    from neuroroute.rag.rerank import FallbackReranker

    main = FakeReranker()
    rr = FallbackReranker(main, FakeReranker(), timeout_s=1)
    result = await Retriever(db, embedder, RagConfig(rerank=False), rr).search(APP, "beads")
    assert result.rerank is None and main.calls == []
