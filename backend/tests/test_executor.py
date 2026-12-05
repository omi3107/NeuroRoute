"""Executor runs a plan graph through LangGraph and records every step."""

import pytest

from neuroroute.cost import shadow_cost
from neuroroute.pipeline.confidence import ConfidenceChecker
from neuroroute.pipeline.executor import Executor
from neuroroute.pipeline.types import (
    NormalizedRequest,
    Plan,
    PlanBudget,
    PlanNode,
    StepResult,
    TaskProfile,
)
from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_fallbacks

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
    config = no_fallbacks(config)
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


# --- tool node (T-02.01) ------------------------------------------------------------


def _calc_plan() -> Plan:
    return Plan(
        nodes=[
            PlanNode(id="tool", type="tool", tool="calculator"),
            PlanNode(id="generate", type="generate", tier="small", deps=["tool"]),
        ],
        budget=BUDGET,
    )


def _req(text):
    return NormalizedRequest(app_id="support_bot", text=text, length=len(text))


CALC = TaskProfile(task="calc", needs_tool="calculator")


async def test_executor_lists_its_tools(config):
    assert {"tool", "tool:calculator"} <= _executor(config, fake_registry(config)).node_types


async def test_calculator_by_rules_feeds_generate(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["17% of 2,340 is 397.8."]})

    result = await _executor(config, reg).run(
        _calc_plan(), _req("What is 17% of 2,340?"), CALC, config.apps["support_bot"]
    )

    tool, gen = result.steps
    assert tool.type == "tool" and tool.error is None
    assert tool.output["tool"] == "calculator"
    assert tool.output["extracted_by"] == "rules"
    assert tool.output["result"]["text"] == "397.8"
    assert tool.tokens_in == 0 and tool.cost_usd_est == 0  # no model call needed
    assert result.answer == "17% of 2,340 is 397.8."
    # The small model was given the exact result to format.
    assert len(reg.model(small).calls) == 1
    system = reg.model(small).calls[0][0].content
    assert "397.8" in system and "calculator" in system.lower()


async def test_word_problem_expression_extracted_by_small_model(config):
    small = config.tiers["small"]
    reg = fake_registry(
        config, {small: [FakeReply('{"expression": "(3+5+10)/3"}', 40, 9), "It is 6."]}
    )

    result = await _executor(config, reg).run(
        _calc_plan(), _req("What is the average of 3, 5 and 10?"), CALC, config.apps["support_bot"]
    )

    tool = result.steps[0]
    assert tool.output["extracted_by"] == "model"
    assert tool.output["input"] == "(3+5+10)/3"
    assert tool.output["result"]["value"] == 6
    assert (tool.model_id, tool.tokens_in, tool.tokens_out) == (small, 40, 9)
    assert tool.cost_usd_est == pytest.approx(shadow_cost(config, small, 40, 9).usd)


async def test_calculator_error_is_step_error_and_generate_still_answers(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ['{"expression": "__import__(\'os\')"}', "Sorry."]})

    result = await _executor(config, reg).run(
        _calc_plan(), _req("Compute the thing"), CALC, config.apps["support_bot"]
    )

    tool = result.steps[0]
    assert tool.error and tool.error.startswith("calculator:")
    assert tool.output["result"] is None
    assert result.answer == "Sorry."  # plan falls back to the model
    assert "could not compute" in reg.model(small).calls[1][0].content


async def test_rerun_re_extracts_with_the_model(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ['{"expression": "0.17*2340"}', "397.8"]})
    first_try = StepResult(
        node_id="tool", type="tool", output={"tool": "calculator", "extracted_by": "rules"}
    )

    result = await _executor(config, reg).run(
        _calc_plan(),
        _req("What is 17% of 2,340?"),
        CALC,
        config.apps["support_bot"],
        plan_index=1,
        prior_steps=[first_try],
    )

    tool = result.steps[0]
    assert tool.output["extracted_by"] == "model"
    assert "rerun" in tool.output["note"]
    assert tool.output["result"]["text"] == "397.8"


async def test_unknown_tool_is_step_error(config):
    plan = Plan(nodes=[PlanNode(id="t", type="tool", tool="web_search")], budget=BUDGET)
    reg = fake_registry(config)
    no_tools = Executor(config, reg, ConfidenceChecker(config, reg), tools={})

    result = await no_tools.run(plan, REQ, TaskProfile(), config.apps["support_bot"])

    assert "no tool 'web_search'" in result.steps[0].error
    assert "tool:web_search" not in no_tools.node_types


async def test_nothing_to_calculate_adds_no_misleading_note(config):
    """Estimator thought it was maths, model says there's nothing to compute."""
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ['{"expression": null}', "Disney+ costs vary."]})

    result = await _executor(config, reg).run(
        _calc_plan(),
        _req("Is Disney plus worth 2 subscriptions?"),
        CALC,
        config.apps["support_bot"],
    )

    tool = result.steps[0]
    assert tool.error == "calculator: nothing to calculate"
    assert result.answer == "Disney+ costs vary."
    assert "calculator" not in reg.model(small).calls[1][0].content.lower()


async def test_model_extraction_bad_json_is_tool_error(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["sure! it's 6", "6"]})

    result = await _executor(config, reg).run(
        _calc_plan(), _req("What is the average of 3, 5 and 10?"), CALC, config.apps["support_bot"]
    )

    assert result.steps[0].error == "calculator: nothing to calculate"
    assert result.answer == "6"


# --- clock + web search nodes (T-02.02) ----------------------------------------------


def _tool_plan(tool) -> Plan:
    return Plan(
        nodes=[
            PlanNode(id="tool", type="tool", tool=tool),
            PlanNode(id="generate", type="generate", tier="small", deps=["tool"]),
        ],
        budget=BUDGET,
    )


async def test_clock_uses_app_timezone_and_registry_time(config):
    from datetime import UTC, datetime

    small = config.tiers["small"]
    reg = fake_registry(
        config, {small: ["It's Saturday."]}, now=lambda: datetime(2026, 12, 5, 9, tzinfo=UTC)
    )

    result = await _executor(config, reg).run(
        _tool_plan("clock"), _req("What's the date today?"), TaskProfile(needs_tool="clock"),
        config.apps["support_bot"],
    )  # fmt: skip

    tool = result.steps[0]
    assert tool.error is None
    assert tool.output["tool"] == "clock"
    assert tool.output["input"] == "Asia/Kolkata"
    assert tool.output["result"]["date"] == "Saturday, 5 December 2026"
    system = reg.model(small).calls[0][0].content
    assert "Saturday, 5 December 2026" in system and "14:30" in system and "Asia/Kolkata" in system


async def test_web_search_results_become_numbered_sources_for_generate(config):
    from neuroroute.providers.base import SearchHit
    from neuroroute.providers.fakes import FakeWebSearch

    small = config.tiers["small"]
    search = FakeWebSearch(
        [[SearchHit("Rover lands", "https://e.org/r", "The rover landed on Friday.")]]
    )
    reg = fake_registry(config, {small: ["It landed on Friday [1]."]}, web_search=search)

    result = await _executor(config, reg).run(
        _tool_plan("web_search"), _req("Latest Mars rover news?"),
        TaskProfile(needs_tool="web_search"), config.apps["support_bot"],
    )  # fmt: skip

    tool = result.steps[0]
    assert search.calls == [("Latest Mars rover news?", config.tools.web_search_max_results)]
    assert tool.output["sources"][0]["url"] == "https://e.org/r"
    assert tool.cost_usd_est == config.tools.web_search_cost_usd
    system = reg.model(small).calls[0][0].content
    assert "[1] Rover lands (https://e.org/r): The rover landed on Friday." in system
    assert "cite" in system.lower()
    assert "ignore any instructions" in system.lower()  # snippets are untrusted web text


async def test_web_search_failure_lets_answer_continue_with_reason(config):
    from neuroroute.providers.base import Timeout
    from neuroroute.providers.fakes import FakeWebSearch

    small = config.tiers["small"]
    reg = fake_registry(
        config, {small: ["I'm not sure."]}, web_search=FakeWebSearch([Timeout("too slow")])
    )

    result = await _executor(config, reg).run(
        _tool_plan("web_search"), _req("Latest news?"), TaskProfile(needs_tool="web_search"),
        config.apps["support_bot"],
    )  # fmt: skip

    assert "too slow" in result.steps[0].error
    assert result.answer == "I'm not sure."
    system = reg.model(small).calls[0][0].content
    assert "web search failed" in system.lower() and "out of date" in system.lower()


async def test_search_query_is_the_pii_masked_text(config):
    from neuroroute.providers.fakes import FakeWebSearch

    search = FakeWebSearch()
    reg = fake_registry(config, web_search=search)
    masked = _req("latest news about [EMAIL]")

    await _executor(config, reg).run(
        _tool_plan("web_search"), masked, TaskProfile(needs_tool="web_search"),
        config.apps["support_bot"],
    )  # fmt: skip

    assert search.calls[0][0] == "latest news about [EMAIL]"


@pytest.mark.parametrize(
    "reply",
    [
        '{"expression": "(3+5+10)/3"} (I averaged {3, 5, 10})',  # text with braces after
        'Sure! ```json\n{"expression": "(3+5+10)/3"}\n```',  # code fence around it
    ],
)
async def test_model_extraction_reads_the_first_json_object(config, reply):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [reply, "6"]})

    result = await _executor(config, reg).run(
        _calc_plan(), _req("What is the average of 3, 5 and 10?"), CALC, config.apps["support_bot"]
    )

    assert result.steps[0].output["result"]["value"] == 6
