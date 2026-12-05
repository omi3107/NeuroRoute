"""Grounding signal + "retrieve again" re-plan (T-03.04, D41). Fake models (D25, D30);
the API test uses the Docker DB (D31)."""

import asyncio

import pytest

from neuroroute.db.pool import Database
from neuroroute.main import create_app
from neuroroute.pipeline.grounding import (
    GroundingChecker,
    claim_sentences,
    parse_verdicts,
    rewrite_queries,
)
from neuroroute.providers.base import ProviderError
from neuroroute.providers.registry import fake_registry
from tests.test_rag_api import (
    QUESTION,
    _load,
    _post,
    standard_tutor,
)


@pytest.fixture
def config(config):
    return standard_tutor(config)


SOURCES = [{"n": 1, "section": "Phonics > Blending", "text": "Blend c-a-t into cat."}]


def test_claim_sentences_drop_short_bits_and_citations():
    answer = "Yes. Blend each sound into cat [1]. Then slide them together [1, 2]!\nHope it helps"
    assert claim_sentences(answer) == [
        "Blend each sound into cat .",
        "Then slide them together !",
        "Hope it helps",
    ]


@pytest.mark.parametrize(
    ("reply", "n", "want"),
    [
        ("1: YES\n2: NO", 2, [True, False]),
        ("1. yes\n2) No\n", 2, [True, False]),
        ("1: YES", 2, None),  # a sentence without a verdict -> no signal
        ("looks fine", 1, None),
    ],
)
def test_parse_verdicts(reply, n, want):
    assert parse_verdicts(reply, n) == want


async def test_checker_scores_fraction_supported_and_lists_missing_claims(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["1: YES\n2: NO"]})
    g = await GroundingChecker(config, reg).check(
        "Blend c-a-t into cat [1]. Children use a magic wand.", SOURCES
    )
    assert g.score == 0.5
    assert g.details["grounding_unsupported"] == ["Children use a magic wand."]
    prompt = reg.model(small).calls[0][1].content
    assert "[1] Phonics > Blending" in prompt and "2. Children use a magic wand." in prompt


async def test_checker_unclear_reply_or_no_claims_is_no_signal(config):
    reg = fake_registry(config, default="maybe")
    checker = GroundingChecker(config, reg)
    assert (await checker.check("Blend c-a-t into cat.", SOURCES)).score is None
    assert (await checker.check("Yes.", SOURCES)).score is None


async def test_rewrite_splits_multi_part_question_and_falls_back(config):
    small = config.tiers["small"]
    reg = fake_registry(
        config, {small: ['{"queries": ["blending sounds", "counting to ten", "blending sounds"]}']}
    )
    queries, call = await rewrite_queries(config, reg, "blend and count?", ["magic wand"])
    assert queries == ["blending sounds", "counting to ten"]
    assert "magic wand" in reg.model(small).calls[0][1].content
    assert call.model_id == small
    bad = fake_registry(config, default="sure!")
    assert (await rewrite_queries(config, bad, "blend?", []))[0] == ["blend?"]


async def test_checker_provider_error_propagates_to_caller(config):
    reg = fake_registry(config, default=ProviderError("down"))
    with pytest.raises(ProviderError):
        await GroundingChecker(config, reg).check("Blend c-a-t into cat.", SOURCES)


# --- API: unsupported answer -> lower confidence -> retrieve again ---


def test_unsupported_answer_triggers_rewrite_and_retrieval_again(config, db_url, tmp_path):
    small = config.tiers["small"]
    script = {
        small: [
            "The lesson teaches blending with a magic wand [1].",  # plan 0 answer
            "1: NO",  # grounding: not in the docs
            '{"queries": ["how to blend sounds", "phonics lesson 1 blending"]}',  # rewrite
            "Say each sound, then slide them together [1].",  # plan 1 answer
            "1: YES",  # grounding ok
        ]
    }
    reg = fake_registry(config, script)
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(create_app(config, reg, Database(db_url)), QUESTION).json()
    trace = body["trace"]

    checks = [s for s in trace["steps"] if s["type"] == "check"]
    first = checks[0]["output"]
    assert first["signals"]["grounding"] == 0.0
    assert first["failed_signal"] == "grounding_failed"
    assert first["passed"] is False
    assert first["details"]["grounding_unsupported"] == [
        "The lesson teaches blending with a magic wand ."
    ]

    [esc] = trace["escalations"]
    assert esc["failed_signal"] == "grounding_failed"
    assert "claim not in the docs → retrieved again" in esc["reason"]

    retrieves = [s for s in trace["steps"] if s["type"] == "retrieve"]
    assert [r["output"]["redo"] for r in retrieves] == [False, True]
    again = retrieves[1]["output"]
    assert again["queries"] == ["how to blend sounds", "phonics lesson 1 blending"]
    assert again["sources"] and [s["n"] for s in again["sources"]] == list(
        range(1, len(again["sources"]) + 1)
    )
    assert retrieves[1]["tokens_out"] > 0  # the rewrite call is counted

    assert checks[-1]["output"]["signals"]["grounding"] == 1.0
    assert body["answer"] == "Say each sound, then slide them together [1]."
    assert body["confidence"] > first["score"]
    assert body["low_confidence"] is False
