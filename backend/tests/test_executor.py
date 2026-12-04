"""Executor runs a plan graph through LangGraph and records every step."""

import pytest

from neuroroute.cost import shadow_cost
from neuroroute.pipeline.confidence import ConfidenceChecker
from neuroroute.pipeline.executor import Executor
from neuroroute.pipeline.types import NormalizedRequest, Plan, PlanBudget, PlanNode, TaskProfile
from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry

REQ = NormalizedRequest(app_id="support_bot", text="What is 2+2?", length=12)
BUDGET = PlanBudget(max_cost_usd=0.01, max_ms=5000, max_steps=4)


def _plan(tier="medium") -> Plan:
    return Plan(
        nodes=[
            PlanNode(id="gen", type="generate", tier=tier),
            PlanNode(id="check", type="check", deps=["gen"]),
        ],
        budget=BUDGET,
    )


def _executor(config, reg):
    return Executor(config, reg, ConfidenceChecker(config, reg))


async def test_runs_two_node_plan_in_order(config):
    medium = config.tiers["medium"]
    reg = fake_registry(config, {medium: [FakeReply("4", tokens_in=30, tokens_out=2)]})
    events = []

    async def emit(name, payload):
        events.append((name, payload["node_id"] if "node_id" in payload else payload["id"]))

    result = await _executor(config, reg).run(
        _plan(), REQ, TaskProfile(), config.apps["support_bot"], emit=emit
    )

    assert result.answer == "4"
    assert result.confidence is not None and 0 <= result.confidence.score <= 1
    assert [s.node_id for s in result.steps] == ["gen", "check"]
    gen = result.steps[0]
    assert (gen.model_id, gen.tokens_in, gen.tokens_out) == (medium, 30, 2)
    assert gen.cost_usd_est == pytest.approx(shadow_cost(config, medium, 30, 2).usd)
    assert events == [
        ("node_start", "gen"),
        ("node_end", "gen"),
        ("node_start", "check"),
        ("node_end", "check"),
    ]
    # The model saw the user's text.
    assert reg.model(medium).calls[0][-1].content == "What is 2+2?"


async def test_provider_error_becomes_step_error(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [RateLimited("429")]})

    result = await _executor(config, reg).run(
        _plan("small"), REQ, TaskProfile(), config.apps["support_bot"]
    )

    assert result.answer is None
    assert "429" in result.steps[0].error
    assert result.steps[1].error is not None  # nothing to check


async def test_unknown_node_type_is_step_error_not_crash(config):
    reg = fake_registry(config)
    plan = Plan(nodes=[PlanNode(id="r", type="retrieve")], budget=BUDGET)

    result = await _executor(config, reg).run(plan, REQ, TaskProfile(), config.apps["support_bot"])

    assert "no handler" in result.steps[0].error
