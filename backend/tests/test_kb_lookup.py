"""D64: apps with a knowledge base look in it for every plain question ("KB
lookup"), not only when keywords match; the docs are used only if relevant.

Run #1 diagnosis: keyword rules flagged retrieval for 45 of 100 KB questions, so
"How do I stop a nosebleed?" was answered from general knowledge or with
"which product do you mean?". A lookup that finds nothing relevant must not
change the answer (no abstain, no retry, no web search) so MMLU / GSM8K-style
questions still get a normal answer."""

import asyncio

import pytest

from neuroroute.db.pool import Database
from neuroroute.pipeline.executor import NOT_IN_KNOWLEDGE
from neuroroute.pipeline.planner import Planner, apply_app_profile
from neuroroute.pipeline.types import TaskProfile
from neuroroute.providers.fakes import FakeReranker
from neuroroute.providers.registry import fake_registry
from tests.conftest import open_app
from tests.test_crag import _retrieve, _Steps
from tests.test_rag_api import APP, _load, _post, standard_tutor


@pytest.fixture
def config(config):
    cfg = standard_tutor(config)
    apps = {k: a.model_copy(update={"knowledge_base": True}) for k, a in cfg.apps.items()}
    return cfg.model_copy(update={"apps": apps})


def test_real_config_gives_every_app_a_knowledge_base():
    from neuroroute.config import load_config

    assert all(a.knowledge_base for a in load_config().apps.values())


def profile(**kw) -> TaskProfile:
    base = {"task": "qa", "complexity_score": 0.2, "difficulty": "easy", "risk": "low"}
    return TaskProfile(**{**base, **kw})


# --- profile + planner (pure) -------------------------------------------------


@pytest.mark.parametrize(
    "kw,want",
    [
        ({}, True),
        ({"task": "calc", "needs_tool": "calculator"}, False),  # maths: tool, not docs
        ({"task": "chat"}, False),
        ({"task": "summarize"}, False),
        ({"needs_retrieval": True}, False),  # already a full retrieve
        ({"task": "doc_qa", "needs_doc": True}, False),  # the user's own doc
        ({"task": "vision_qa", "needs_vision": True}, False),
    ],
)
def test_kb_lookup_only_for_plain_questions(config, kw, want):
    app = config.apps[APP]
    assert app.knowledge_base
    assert apply_app_profile(profile(**kw), app).kb_lookup is want


def test_no_lookup_for_app_without_knowledge_base(config):
    app = config.apps[APP].model_copy(update={"knowledge_base": False})
    assert apply_app_profile(profile(), app).kb_lookup is False


def test_planner_adds_optional_retrieve_and_keeps_it_on_escalation(config):
    app = config.apps[APP]
    planner = Planner(config)
    p = apply_app_profile(profile(), app)
    plan = planner.plan(p, app, None)
    node = next(n for n in plan.nodes if n.type == "retrieve")
    assert node.optional and "knowledge base" in node.reason
    bigger = planner.escalate(p, plan, "large", set(), "unsure")
    assert next(n for n in bigger.nodes if n.type == "retrieve").optional
    # an escalation that asks for retrieval makes it a full (required) retrieve
    full = planner.escalate(p, plan, "small", {"retrieve"}, "non-answer")
    assert not next(n for n in full.nodes if n.type == "retrieve").optional


# --- executor + pipeline (Docker DB) -----------------------------------------

GENERAL = {"app_id": APP, "text": "What is the capital of France?"}
KB_NO_KEYWORD = {"app_id": APP, "text": "How do I join sounds together into a word?"}


def test_irrelevant_lookup_is_ignored_and_the_model_answers(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["Paris."]}, reranker=_Steps([0.01]))
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), GENERAL).json()

    assert body["answer"] == "Paris." and body["answer"] != NOT_IN_KNOWLEDGE
    out = _retrieve(body)["output"]
    assert out["optional"] is True and out["sources"] == []
    assert out["crag"]["action"] == "not_relevant" and "retry" not in out["crag"]
    assert out["error"] is None
    assert body["sources"] == []
    assert len(reg.model(small).calls) == 1  # no rewrite call, only the answer
    prompt = reg.model(small).calls[0][0].content
    assert "Blending" not in prompt  # weak docs never reach the model


def test_relevant_lookup_answers_from_the_docs(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["Say each sound, then blend them [1]."]},
                        reranker=FakeReranker())  # fmt: skip
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), KB_NO_KEYWORD).json()

    out = _retrieve(body)["output"]
    assert out["optional"] is True and out["crag"]["action"] == "use_docs"
    assert body["sources"] and body["sources"][0]["kind"] == "doc"
