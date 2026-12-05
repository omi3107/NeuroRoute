"""API-level RAG tests (T-03.02): a question about app content runs `retrieve`, the
answer cites [n], and the response's sources map to stored chunks. Fake models and
embedder (D25, D30); Docker DB (D31)."""

import asyncio
from pathlib import Path

import asyncpg
import pytest
from fastapi.testclient import TestClient

from neuroroute.db.pool import Database
from neuroroute.main import create_app
from neuroroute.providers.base import SearchHit
from neuroroute.providers.fakes import FakeWebSearch
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.ingest import ingest_folder
from tests.conftest import no_db_app

APP = "venturexr_tutor"
OTHER = "support_bot"
QUESTION = {"app_id": APP, "text": "What does phonics lesson 1 teach about blending?"}

LESSON = """---
title: Phonics Lesson 1
source_url: https://example.org/phonics-1
---
# Phonics Lesson 1

## Blending

Blend c-a-t into cat by saying each sound, then sliding them together.
"""
SUPPORT = (
    "# Refunds\n\n## Lesson refunds\n\nA phonics lesson refund about blending takes 14 days.\n"
)


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


async def _load(url: str, tmp: Path, registry) -> None:
    (tmp / "tutor").mkdir()
    (tmp / "tutor" / "phonics.md").write_text(LESSON, encoding="utf-8")
    (tmp / "support").mkdir()
    (tmp / "support" / "refunds.md").write_text(SUPPORT, encoding="utf-8")
    conn = await asyncpg.connect(url)
    try:
        await conn.execute("DELETE FROM documents WHERE app_id = ANY($1)", [APP, OTHER])
        await ingest_folder(conn, registry.embedder, APP, tmp / "tutor")
        await ingest_folder(conn, registry.embedder, OTHER, tmp / "support")
    finally:
        await conn.close()


def standard_tutor(config):
    """These tests are about RAG, not app profiles (T-05.01): give the tutor standard
    safety so child-safety verify calls don't use up the scripted fake replies."""
    tutor = config.apps[APP].model_copy(update={"safety_level": "standard"})
    return config.model_copy(update={"apps": {**config.apps, APP: tutor}})


@pytest.fixture
def config(config):
    return standard_tutor(config)


@pytest.fixture
def small(config):
    return config.tiers["small"]


def test_app_question_retrieves_and_answer_cites_doc_sources(config, db_url, tmp_path, small):
    reg = fake_registry(config, {small: ["Say each sound, then slide them together [1]."]})
    asyncio.run(_load(db_url, tmp_path, reg))

    body = _post(create_app(config, reg, Database(db_url)), QUESTION).json()

    trace = body["trace"]
    assert trace["profile"]["needs_retrieval"] is True
    assert [n["type"] for n in trace["plans"][0]["nodes"]][:2] == ["retrieve", "generate"]
    retrieve = trace["steps"][0]
    assert retrieve["type"] == "retrieve" and retrieve["error"] is None
    assert retrieve["model_id"] == config.embedding.model  # query embedding is traced
    assert retrieve["output"]["query"] == QUESTION["text"]

    # the answering model got the parent section as source [1]
    prompt = reg.model(small).calls[0][0].content
    assert "[1] Phonics Lesson 1 > Blending" in prompt
    assert "slide" in prompt.lower() or "sliding" in prompt

    [src] = [s for s in body["sources"] if s["cited"]]
    assert src["n"] == 1
    assert src["kind"] == "doc"
    assert src["source"] == "phonics.md"
    assert src["url"] == "https://example.org/phonics-1"
    assert "text" not in src  # parent text stays in the trace, not the response
    assert all(s["source"] != "refunds.md" for s in body["sources"])  # app filter
    assert trace["steps"][-1]["output"]["signals"]["citations"] == 1.0

    async def chunk_ids():
        conn = await asyncpg.connect(db_url)
        try:
            row = await conn.fetchrow(
                "SELECT id, parent_id FROM chunks WHERE id = $1::uuid", src["chunk_id"]
            )
            return str(row["parent_id"])
        finally:
            await conn.close()

    assert asyncio.run(chunk_ids()) == src["parent_id"]  # citation maps to stored chunks


def test_citing_a_source_that_does_not_exist_fails_the_check(config, db_url, tmp_path, small):
    reg = fake_registry(config, {small: ["It is about blending [4]."]}, default="Blending [1].")
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(create_app(config, reg, Database(db_url)), QUESTION).json()
    first_check = next(s for s in body["trace"]["steps"] if s["type"] == "check")
    assert first_check["output"]["signals"]["citations"] == 0.0


def test_docs_and_web_results_share_one_numbering(config, db_url, tmp_path, small):
    search = FakeWebSearch([[SearchHit("News", "https://news.example/a", "phonics news")]])
    reg = fake_registry(config, {small: ["Blending [1]; also in the news [2]."]}, web_search=search)
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(
        create_app(config, reg, Database(db_url)),
        {
            "app_id": APP,
            "text": "What does phonics lesson 1 teach about blending? Any latest news on it today?",
        },
    ).json()
    kinds = [(s["n"], s["kind"]) for s in body["sources"]]
    assert kinds[0] == (1, "doc")
    assert kinds[-1] == (len(kinds), "web")
    prompt = reg.model(small).calls[0][0].content
    assert f"[{len(kinds)}] News (https://news.example/a)" in prompt
    assert all(s["cited"] for s in body["sources"] if s["n"] in (1, 2))


def test_without_a_database_retrieve_is_skipped_and_the_answer_still_comes(config, small):
    reg = fake_registry(config, {small: ["Blending joins sounds."]})
    body = _post(no_db_app(config, reg), QUESTION).json()
    assert body["answer"] == "Blending joins sounds."
    reasons = " ".join(body["trace"]["plans"][0]["reasons"])
    assert "needs app content → retrieve: 'retrieve' not built yet → skipped" in reasons
    assert body["sources"] == []


def test_main_rate_limited_falls_back_to_local_and_trace_says_so(config, db_url, tmp_path, small):
    from neuroroute.providers.base import RateLimited
    from neuroroute.providers.fakes import FakeReranker

    local = FakeReranker()
    reg = fake_registry(
        config,
        {small: ["Blending [1]."]},
        reranker=FakeReranker([RateLimited("cohere: rate limited (429)")]),
        local_reranker=local,
    )
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(create_app(config, reg, Database(db_url)), QUESTION).json()
    rerank = body["trace"]["steps"][0]["output"]["rerank"]
    assert rerank["used"] == "local"
    assert "429" in rerank["fallback_reason"]
    assert rerank["ms"] >= 0
    assert len(local.calls) == 1
    assert body["answer"] == "Blending [1]."
