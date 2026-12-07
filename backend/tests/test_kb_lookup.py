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
    assert "did not cover" not in prompt  # D69: no "docs didn't cover it" note


def test_relevant_lookup_answers_from_the_docs(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["Say each sound, then blend them [1]."]},
                        reranker=FakeReranker())  # fmt: skip
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), KB_NO_KEYWORD).json()

    out = _retrieve(body)["output"]
    assert out["optional"] is True and out["crag"]["action"] == "use_docs"
    assert body["sources"] and body["sources"][0]["kind"] == "doc"


# --- D69: speed on maths word problems ---------------------------------------

WORD_PROBLEMS = [
    "Janet's ducks lay 16 eggs per day. She eats three for breakfast and bakes muffins "
    "with four. She sells the rest for $2 each. How much does she make every day?",
    "There are 20 beads. I take away 6. How many are left?",
    "Each live class lasts 90 minutes, two per week, for 8 weeks. How many hours is that in total?",
]
NOT_WORD_PROBLEMS = [
    "How do I join sounds together into a word?",  # KB question, no numbers
    "How many players can join a session?",  # KB question, no numbers
    "My order 2 weeks ago never came. What should I do?",  # one number, no quantity ask
]


@pytest.mark.parametrize("text", WORD_PROBLEMS)
def test_maths_word_problem_is_self_contained_and_skips_the_kb(config, text):
    from tests.test_estimator import _profile

    p = _profile(config, text)
    assert p.self_contained is True
    assert any("self-contained" in r for r in p.reasons)
    out = apply_app_profile(p, config.apps[APP])
    assert out.kb_lookup is False
    plan = Planner(config).plan(out, config.apps[APP], None)
    assert not any(n.type == "retrieve" for n in plan.nodes)


@pytest.mark.parametrize("text", NOT_WORD_PROBLEMS)
def test_kb_questions_still_look_in_the_kb(config, text):
    from tests.test_estimator import _profile

    p = _profile(config, text)
    assert p.self_contained is False
    if p.task == "qa" and not p.needs_retrieval:
        assert apply_app_profile(p, config.apps[APP]).kb_lookup is True


def test_kb_keyword_still_retrieves_even_with_numbers(config):
    from tests.test_estimator import _profile

    p = _profile(config, "I use the headset for 2 hours with a break every 30 minutes. "
                         "How many breaks do I take?")  # fmt: skip
    assert p.needs_retrieval is True  # 'headset' → the device guide, numbers or not


def test_irrelevant_lookup_adds_no_note_to_the_prompt():
    """D69: a KB lookup with nothing relevant must be silent; the old note made the
    model write 'the app's documents did not cover this' on every maths item."""
    from neuroroute.pipeline.executor import _tool_note

    out = {"node": "retrieve", "optional": True, "sources": [], "error": None,
           "crag": {"action": "not_relevant"}}  # fmt: skip
    assert _tool_note(out) is None
    # a required retrieve that found nothing still tells the model
    assert "did not cover" in _tool_note({**out, "optional": False, "crag": None})


def test_calculator_note_advises_when_a_model_set_up_the_expression():
    """Live bug (7 Dec): the helper set up 31-6-23 for an age puzzle (right: 14) and the
    note forced "do not recompute", so the answer was wrong. Model-made setups advise."""
    from neuroroute.pipeline.executor import _tool_note

    base = {"tool": "calculator", "input": "31-6-23", "result": {"text": "2"}}
    by_model = _tool_note({**base, "extracted_by": "model"})
    assert "may not match" in by_model and "do not recompute" not in by_model
    by_rules = _tool_note({**base, "extracted_by": "rules"})
    assert "do not recompute" in by_rules


def test_backup_grader_is_another_family_and_not_the_failed_one(config):
    from neuroroute.pipeline.executor import _backup_grader

    pick = _backup_grader(config, "openai/gpt-oss-20b", "gemini-3.5-flash-lite")
    assert pick is not None and pick != "gemini-3.5-flash-lite"
    assert config.model(pick).family != config.model("openai/gpt-oss-20b").family
