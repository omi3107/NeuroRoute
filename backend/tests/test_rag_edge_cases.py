"""Edge cases found in the T-03.04..07 review, one test per fix. Fakes only (D25)."""

import asyncio

import pytest

from neuroroute.db.pool import Database
from neuroroute.main import create_app
from neuroroute.pipeline.executor import _grade_all, _grounding_failed_last, _merge_results
from neuroroute.pipeline.grounding import GroundingChecker, claim_sentences
from neuroroute.pipeline.types import StepResult
from neuroroute.providers.base import SearchHit
from neuroroute.providers.fakes import FakeWebSearch
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.context_notes import ContextNoter
from neuroroute.rag.ingest import main
from neuroroute.rag.retriever import Hit, SearchResult
from tests.test_crag import RETRY, UNRELATED, _retrieve
from tests.test_rag_api import _load, _post


def _hit(chunk_id, score, parent_id=None):
    return Hit(
        chunk_id=chunk_id,
        parent_id=parent_id,
        app_id="a",
        content="c",
        parent_content=None,
        title="t",
        metadata={},
        doc_metadata={},
        score=0.0,
        vector_rank=1,
        keyword_rank=None,
        rerank_score=score,
    )


def _src(n, chunk_id, parent_id=None):
    return {"n": n, "chunk_id": chunk_id, "parent_id": parent_id, "source": chunk_id}


def test_merge_keeps_parentless_sources_apart():
    a = SearchResult("q1", [_hit("c1", 1)], [_src(1, "c1")])
    b = SearchResult("q2", [_hit("c2", 1)], [_src(1, "c2")])
    merged = _merge_results([a, b], max_sources=5)
    assert [s["chunk_id"] for s in merged.sources] == ["c1", "c2"]
    assert [s["n"] for s in merged.sources] == [1, 2]


def test_grade_each_query_on_its_own_reranker_scale():
    cohere = SearchResult("q1", [_hit("c1", 0.02)], rerank={"used": "cohere"})
    local = SearchResult("q2", [_hit("c2", 2.0)], rerank={"used": "local"})  # logit 2 -> 0.88
    grade = _grade_all([cohere, local], 0.1)
    assert grade["weak"] is False and grade["top"] == pytest.approx(0.8808, abs=1e-3)
    assert _grade_all([cohere], 0.1)["weak"] is True


def _check(plan_index, failed):
    return StepResult(
        plan_index=plan_index,
        node_id="check",
        type="check",
        output={"failed_signal": failed},
    )


def test_retrieve_again_only_right_after_a_grounding_failure():
    retrieve = StepResult(plan_index=0, node_id="retrieve", type="retrieve", output={})
    assert _grounding_failed_last([retrieve, _check(0, "grounding_failed")]) is True
    assert _grounding_failed_last([retrieve, _check(0, "disagreement")]) is False
    assert _grounding_failed_last([]) is False


def test_abbreviations_do_not_split_sentences():
    answer = "Use 5 ml, e.g. the spoon in the box [1]. Dr. Rao says rest well. Call 112 now."
    assert claim_sentences(answer) == [
        "Use 5 ml, e.g. the spoon in the box .",
        "Dr. Rao says rest well.",
        "Call 112 now.",
    ]


async def test_grounding_sees_web_sources_too(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["1: YES\n2: YES"]})
    sources = [
        {"n": 1, "kind": "doc", "section": "Phonics > Blending", "text": "Blend c-a-t."},
        {"n": 2, "kind": "web", "title": "News", "snippet": "New phonics app out today."},
    ]
    g = await GroundingChecker(config, reg).check(
        "You blend c-a-t into cat [1]. A new phonics app came out today [2].", sources
    )
    assert g.score == 1.0
    prompt = reg.model(small).calls[0][1].content
    assert "[2] News (web)\nNew phonics app out today." in prompt


async def test_blank_note_is_not_cached_and_same_chunk_costs_one_call(config, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["   ", "A real note."]})
    noter = ContextNoter(config, reg, tmp_path / "n.sqlite")
    try:
        assert await noter.notes("T", "S", "parent", ["same", "same"]) == ["", ""]
        assert noter.calls == 1 and noter.failed == 1  # duplicate chunk: one call
        assert await noter.notes("T", "S", "parent", ["same"]) == ["A real note."]
        assert noter.calls == 2  # the blank note was retried, not served from cache
    finally:
        noter.close()


async def test_edited_section_refreshes_notes_of_unchanged_chunks(config, tmp_path):
    reg = fake_registry(config, default="note")
    noter = ContextNoter(config, reg, tmp_path / "n.sqlite")
    try:
        await noter.notes("T", "S", "old section text", ["child"])
        await noter.notes("T", "S", "new section text", ["child"])
        assert noter.calls == 2
    finally:
        noter.close()


def test_cli_all_rejects_app_or_folder(tmp_path):
    with pytest.raises(SystemExit, match="--all"):
        main(["--all", "--app", "support_bot"])


def test_trace_has_ms_and_cost_per_rag_substep(config, db_url, tmp_path):
    small = config.tiers["small"]
    web = FakeWebSearch([[SearchHit("Mars", "https://news.example/mars", "Olympus Mons")]])
    reg = fake_registry(config, {small: [RETRY, "Olympus Mons [1]."]}, web_search=web)
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(create_app(config, reg, Database(db_url)), UNRELATED).json()
    step = next(s for s in body["trace"]["steps"] if s["type"] == "retrieve")
    subs = step["output"]["substeps"]
    assert [s["step"] for s in subs] == ["search", "crag_retry", "search", "web_search"]
    assert all(s["ms"] >= 0 and s["cost_usd_est"] >= 0 for s in subs)
    assert subs[0]["rerank"]["used"] == "fake"  # which re-ranker ran, per search
    assert step["cost_usd_est"] == pytest.approx(sum(s["cost_usd_est"] for s in subs))
    assert _retrieve(body)["output"]["crag"]["action"] == "web_search"
