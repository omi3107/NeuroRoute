"""RAG helper calls under the final providers (D67, D84): helper and its backups
via `fallbacks.helper`; "both 429" means every helper in the chain. Fake clients only (D25, D30)."""

import asyncio

import pytest

from neuroroute.db.pool import Database
from neuroroute.pipeline.grounding import (
    GroundingChecker,
    _parse_queries,
    parse_verdicts,
    rewrite_queries,
)
from neuroroute.providers.base import RateLimited
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.context_notes import ContextNoter, _clean_note
from tests.conftest import open_app
from tests.test_crag import UNRELATED, _retrieve
from tests.test_rag_api import _load, _post

SOURCES = [{"n": 1, "kind": "doc", "section": "Phonics > Blending", "text": "Blend c-a-t."}]
CLAIMS = "You blend c-a-t into cat [1]. Children use a magic wand."


@pytest.fixture
def ids(config):
    backups = config.fallbacks["helper"]
    assert backups, "config must give the helper a fallback (D67)"
    return config.helper, backups[0]


# --- fallback answers ---------------------------------------------------------


async def test_grounding_falls_back_to_backup_helper(config, ids):
    helper, backup = ids
    reg = fake_registry(config, {helper: [RateLimited("429")], backup: ["1: YES\n2: NO"]})
    g = await GroundingChecker(config, reg).check(CLAIMS, SOURCES)
    assert g.score == 0.5
    assert g.calls[0].model_id == backup  # named and priced as the model that answered


async def test_rewrite_falls_back_to_backup_helper(config, ids):
    helper, backup = ids
    reg = fake_registry(
        config, {helper: [RateLimited("429")], backup: ['{"queries": ["blend sounds"]}']}
    )
    queries, call = await rewrite_queries(config, reg, "blend?", [])
    assert queries == ["blend sounds"] and call.model_id == backup


async def test_context_note_falls_back_to_backup_helper(config, ids, tmp_path):
    helper, backup = ids
    reg = fake_registry(
        config, {helper: [RateLimited("429")], backup: ['Note: "From Lesson 1, Blending."']}
    )
    noter = ContextNoter(config, reg, tmp_path / "n.sqlite")
    try:
        assert await noter.notes("Lesson 1", "Blending", "text", ["child"]) == [
            "From Lesson 1, Blending."
        ]
        assert noter.failed == 0
    finally:
        noter.close()


# --- other models' output styles ---------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "1: YES\n2: NO",
        "**1:** YES\n**2:** NO",
        "- 1) yes\n- 2) no",
        "Sentence 1: YES\nSentence 2: NO",
        "Here are my verdicts:\n1. YES\n2. NO\nHope this helps.",
    ],
)
def test_verdicts_in_other_styles(reply):
    assert parse_verdicts(reply, 2) == [True, False]


@pytest.mark.parametrize(
    ("reply", "want"),
    [
        ('{"queries": ["a", "b"]}', ["a", "b"]),
        ('```json\n{"queries": ["a"]}\n```', ["a"]),
        ('Sure! {"queries": ["a"]} Let me know {if} you need more.', ["a"]),
        ('["a", "b"]', ["a", "b"]),  # a bare list
        ('Based on [1]: {"queries": ["a"]}', ["a"]),  # citation list before the JSON
        ('{"queries": "a"}', []),  # wrong type
        ('{"queries": [1, "", " a "]}', ["a"]),
        ("{broken json", []),
        ("no json at all", []),
    ],
)
def test_query_json_in_other_styles(reply, want):
    assert _parse_queries(reply) == want


async def test_malformed_json_from_backup_searches_the_original_question(config, ids):
    helper, backup = ids
    reg = fake_registry(config, {helper: [RateLimited("429")], backup: ["{queries: [oops"]})
    queries, _ = await rewrite_queries(config, reg, "blend?", [])
    assert queries == ["blend?"]


def test_clean_note_strips_labels_and_quotes():
    assert _clean_note('**Note:** "From Lesson 1."\n') == "From Lesson 1."
    assert _clean_note("Context note: From Lesson 1.") == "From Lesson 1."
    assert _clean_note("From Lesson 1.") == "From Lesson 1."


# --- 429 on both --------------------------------------------------------------


async def test_both_helpers_429_note_is_left_empty_and_retried_later(config, ids, tmp_path):
    helper, backup = ids
    reg = fake_registry(
        config,
        {
            helper: [RateLimited("429")],
            **{b: [RateLimited("429")] for b in config.fallbacks["helper"]},
        },
        default="Later note.",
    )
    noter = ContextNoter(config, reg, tmp_path / "n.sqlite")
    try:
        assert await noter.notes("T", "S", "p", ["child"]) == [""]
        assert noter.failed == 1
    finally:
        noter.close()


async def test_both_helpers_429_grounding_raises_for_the_checker_to_catch(config, ids):
    # ConfidenceChecker catches the ProviderError -> no grounding signal (fail soft)
    helper, backup = ids
    reg = fake_registry(
        config,
        {
            helper: [RateLimited("429")],
            **{b: [RateLimited("429")] for b in config.fallbacks["helper"]},
        },
    )
    with pytest.raises(RateLimited):
        await GroundingChecker(config, reg).check(CLAIMS, SOURCES)


def test_both_helpers_429_crag_retry_still_answers(config, db_url, tmp_path, ids):
    """Weak docs -> CRAG rewrite fails on both helpers -> search the original question
    again, then abstain; the request still answers instead of erroring."""
    helper, backup = ids
    reg = fake_registry(
        config,
        {
            helper: [RateLimited("429")],
            **{b: [RateLimited("429")] for b in config.fallbacks["helper"]},
        },
    )
    reg.web_search = None
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), UNRELATED).json()
    out = _retrieve(body)
    assert out["error"] is None or "corrective" in out["error"]
    retry = next(s for s in out["output"]["substeps"] if s["step"] == "crag_retry")
    assert "429" in retry["error"]
    assert out["output"]["crag"]["action"] == "not_in_knowledge"
    assert body["answer"]
