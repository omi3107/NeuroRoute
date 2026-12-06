"""Edge cases found in the SPEC-01 review: empty answers, crashing nodes, repeated
same-tier fixes, a config with one model family, NUL characters in saved text."""

import asyncpg
from fastapi.testclient import TestClient

from neuroroute.db.pool import Database
from neuroroute.db.traces import save_request, strip_nul
from neuroroute.pipeline.confidence import ConfidenceChecker
from neuroroute.pipeline.controller import Controller
from neuroroute.pipeline.executor import Executor, check_handler
from neuroroute.pipeline.planner import Planner
from neuroroute.pipeline.types import (
    Confidence,
    NormalizedRequest,
    Plan,
    PlanBudget,
    PlanNode,
    Replan,
    StepResult,
    TaskProfile,
    Totals,
    Trace,
    Usage,
)
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

REQ = NormalizedRequest(app_id="support_bot", text="What is 2+2?", length=12)
PLAN = Plan(
    nodes=[
        PlanNode(id="generate", type="generate", tier="small"),
        PlanNode(id="check", type="check", deps=["generate"]),
    ],
    budget=PlanBudget(max_cost_usd=0.01, max_ms=5000, max_steps=4),
)


# --- empty answer: never returned, escalates instead ----------------------------------


def test_empty_answer_is_an_error_and_escalates(config):
    small, medium = config.tiers["small"], config.tiers["medium"]
    reg = fake_registry(config, {small: ["   "], medium: ["Hello!"]})
    with TestClient(no_db_app(config, reg)) as client:
        body = client.post("/v1/infer", json={"app_id": "ar_assistant", "text": "hi"}).json()

    assert body["answer"] == "Hello!"
    first = body["trace"]["steps"][0]
    assert (first["type"], first["output"]) == ("generate", None)
    assert first["error"] == "model returned an empty answer"
    assert first["tokens_out"] > 0  # the empty call still cost tokens
    assert len(body["trace"]["escalations"]) == 1


# --- a crashing node is recorded, not a 500 --------------------------------------------


async def test_node_crash_is_recorded_as_step_error(config):
    reg = fake_registry(config)

    async def boom(node, ctx):
        raise RuntimeError("bug in handler")

    ex = Executor(
        config,
        reg,
        ConfidenceChecker(config, reg),
        handlers={"generate": boom, "check": check_handler},
    )
    result = await ex.run(PLAN, REQ, TaskProfile(), config.apps["support_bot"])

    assert result.answer is None
    gen, check = result.steps
    assert gen.error == "internal error: RuntimeError: bug in handler"
    assert check.error == "no answer to check"


# --- same-tier fixes are tried once, then the ladder -----------------------------------

WITH_CALC = {"generate", "verify", "check", "tool", "tool:calculator"}


def test_tool_rerun_not_repeated(config):
    profile = TaskProfile(
        task="calc", difficulty="medium", complexity_score=0.5, needs_tool="calculator"
    )
    planner = Planner(config, available=WITH_CALC)
    plan = planner.plan(profile, config.apps["ar_assistant"], None)
    ctrl = Controller(config, planner)
    conf = Confidence(score=0.2, failed_signal="tool_disagreement", threshold=0.7, passed=False)
    usage = Usage(ms=10, steps=3, plans=1)
    app = config.apps["ar_assistant"]

    first = ctrl.decide(conf, profile, app, plan, usage)
    assert isinstance(first, Replan) and "rerun the tool" in first.reason

    again = ctrl.decide(conf, profile, app, first.plan, usage, frozenset({"tool_disagreement"}))
    assert isinstance(again, Replan)
    assert "rerun the tool already tried once →" in again.reason
    assert "medium → large" in again.reason


# --- one model family only: second opinion skipped with a reason, no crash -------------


async def test_no_other_family_skips_second_opinion(config, monkeypatch):
    def none_left(*a, **k):
        raise ValueError("no general model outside family 'x' in config")

    monkeypatch.setattr("neuroroute.pipeline.confidence.other_family", none_left)
    medium = config.tiers["medium"]
    checker = ConfidenceChecker(config, fake_registry(config))
    steps = [StepResult(node_id="generate", type="generate", model_id=medium, output="4")]
    profile = TaskProfile(difficulty="medium", complexity_score=0.5)

    conf, calls = await checker.check("2+2?", "4", steps, profile, config.apps["support_bot"])

    assert calls == []
    assert "no general model outside family" in conf.details["second_opinion_error"]


# --- NUL characters: Postgres can't store them --------------------------------------


def test_strip_nul_cleans_nested_strings():
    assert strip_nul({"a": ["x\x00y", 1, {"b": "\x00"}], "c": None}) == {
        "a": ["xy", 1, {"b": ""}],
        "c": None,
    }


async def test_answer_with_nul_is_saved(db_url):
    normalized = NormalizedRequest(app_id="support_bot", text="hi", length=2)
    trace = Trace(
        normalized=normalized,
        profile=TaskProfile(),
        plans=[PLAN],
        steps=[StepResult(node_id="generate", type="generate", output="bad\x00reply")],
        totals=Totals(cost_usd_est=0.0, ms=1.0, tokens={"in": 0, "out": 0}),
    )
    rid = "00000000-0000-4000-8000-000000000001"
    db = Database(db_url)
    try:
        await save_request(
            db,
            request_id=rid,
            app_id="support_bot",
            input_text="hi",
            input_types=["text"],
            answer="bad\x00reply",
            confidence=0.9,
            low_confidence=False,
            status="ok",
            trace=trace,
        )
    finally:
        await db.close()
    conn = await asyncpg.connect(db_url)
    try:
        row = await conn.fetchrow("SELECT answer FROM requests WHERE id = $1::uuid", rid)
    finally:
        await conn.close()
    assert row["answer"] == "badreply"


def test_empty_answer_over_budget_still_escalates_to_an_answer(config):
    """Smoke run (6 Dec): empty small answer + budget used = request failed.
    With no answer yet, the budget must not stop escalation."""
    small, medium = config.tiers["small"], config.tiers["medium"]
    tiny = {k: (v.model_copy(update={"max_ms": 1}) if hasattr(v, "max_ms") else v)
            for k, v in config.auto_budget}  # fmt: skip
    cfg = config.model_copy(update={"auto_budget": config.auto_budget.model_copy(update=tiny)})
    reg = fake_registry(cfg, {small: [""], medium: ["Hello!"]})
    with TestClient(no_db_app(cfg, reg)) as client:
        body = client.post("/v1/infer", json={"app_id": "ar_assistant", "text": "hi"}).json()
    assert body["answer"] == "Hello!"
    assert len(body["trace"]["escalations"]) == 1
