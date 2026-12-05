"""Per-stage planner tests (T-01.04): tiers, extra nodes, budget, reasons."""

import pytest

from neuroroute.pipeline.planner import Planner
from neuroroute.pipeline.types import BudgetIn, TaskProfile

ALL = None  # every node type available
SPEC01_ONLY = {"generate", "check"}


def _plan(config, profile, app="support_bot", budget=None, available=ALL, table=None):
    return Planner(config, available=available, routing_table=table).plan(
        profile, config.apps[app], budget
    )


def _shape(plan):
    return [(n.type, n.tier) if n.tier else n.type for n in plan.nodes]


@pytest.mark.parametrize(
    ("score", "tier"),
    [
        (0.0, "small"),
        (0.34, "small"),
        (0.35, "medium"),
        (0.69, "medium"),
        (0.7, "large"),
        (1, "large"),
    ],
)
def test_tier_follows_complexity_cutoffs(config, score, tier):
    plan = _plan(config, TaskProfile(complexity_score=score))
    assert _shape(plan) == [("generate", tier), "check"]
    gen = plan.nodes[0]
    assert gen.reason.startswith(f"complexity {score:.2f}") and tier in gen.reason


def test_risky_adds_verify_before_check(config):
    plan = _plan(config, TaskProfile(risk="high", needs_verification=True))
    assert _shape(plan) == [("generate", "small"), ("verify", "large"), "check"]
    verify, check = plan.nodes[1], plan.nodes[2]
    assert verify.deps == ["generate"]
    assert check.deps == ["generate", "verify"]
    assert "risk=high" in verify.reason


def test_tool_retrieve_run_in_parallel_before_generate(config):
    profile = TaskProfile(needs_tool="calculator", needs_retrieval=True)
    plan = _plan(config, profile)
    assert _shape(plan) == ["tool", "retrieve", ("generate", "small"), "check"]
    assert plan.nodes[0].deps == [] and plan.nodes[1].deps == []
    assert plan.nodes[2].deps == ["tool", "retrieve"]


def test_unbuilt_node_types_skipped_with_reason(config):
    profile = TaskProfile(
        needs_tool="web_search", needs_retrieval=True, needs_verification=True, risk="high"
    )
    plan = _plan(config, profile, available=SPEC01_ONLY)
    assert _shape(plan) == [("generate", "small"), "check"]
    assert plan.nodes[0].deps == []
    skipped = [r for r in plan.reasons if "not built yet" in r]
    assert len(skipped) == 3
    assert any("'tool'" in r and "web_search" in r for r in skipped)


def test_only_approved_node_types(config):
    profile = TaskProfile(
        needs_tool="clock", needs_retrieval=True, needs_vision=True, needs_doc=True,
        needs_verification=True,
    )  # fmt: skip
    approved = {"retrieve", "vision", "doc_read", "tool", "generate", "verify", "check"}
    assert {n.type for n in _plan(config, profile).nodes} <= approved


def test_every_node_and_budget_has_a_reason(config):
    plan = _plan(config, TaskProfile(risk="high", needs_verification=True, needs_tool="clock"))
    assert all(n.reason for n in plan.nodes)
    assert plan.reasons[0].startswith("plan: ")
    assert sum(r.startswith("budget:") for r in plan.reasons) == 3


def test_pure_same_input_same_plan(config):
    p = TaskProfile(complexity_score=0.5, risk="high", needs_verification=True)
    assert _plan(config, p) == _plan(config, p)


# --- budget ----------------------------------------------------------------------


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard"])
def test_auto_budget_by_difficulty(config, difficulty):
    auto = getattr(config.auto_budget, difficulty)
    app = config.apps["venturexr_tutor"]
    b = _plan(config, TaskProfile(difficulty=difficulty), app="venturexr_tutor").budget
    assert b.max_cost_usd == min(auto.max_cost_usd, app.cost_cap_usd)
    assert b.max_ms == min(auto.max_ms, app.latency_target_ms)  # app caps bound Auto
    assert b.max_steps == config.auto_budget.max_steps


def test_auto_budget_high_risk_multiplier(config):
    easy, m = config.auto_budget.easy, config.auto_budget.high_risk_multiplier
    b = _plan(config, TaskProfile(risk="high"), app="venturexr_tutor").budget
    assert b.max_cost_usd == pytest.approx(easy.max_cost_usd * m)
    assert b.max_ms == min(round(easy.max_ms * m), config.apps["venturexr_tutor"].latency_target_ms)


def test_app_cost_cap_is_safety_net_in_auto_mode(config):
    app = config.apps["support_bot"]  # cap 0.005 < hard auto 0.020
    plan = _plan(config, TaskProfile(difficulty="hard"), app="support_bot")
    assert plan.budget.max_cost_usd == app.cost_cap_usd
    assert any("cost cap" in r for r in plan.reasons)


def test_user_budget_respected(config):
    given = BudgetIn(max_cost_usd=0.004, max_ms=1234)  # within support_bot caps
    plan = _plan(config, TaskProfile(difficulty="hard"), budget=given)
    assert (plan.budget.max_cost_usd, plan.budget.max_ms) == (0.004, 1234)
    assert sum("from caller" in r for r in plan.reasons) == 2


def test_partial_user_budget_rest_from_auto(config):
    plan = _plan(config, TaskProfile(), app="venturexr_tutor", budget=BudgetIn(max_ms=500))
    assert plan.budget.max_ms == 500
    assert plan.budget.max_cost_usd == config.auto_budget.easy.max_cost_usd


# --- routing table hook ----------------------------------------------------------


class _Table:
    def __init__(self, entry):
        self.entry = entry

    def lookup(self, task, complexity_score):
        return self.entry


def test_routing_table_overrides_cutoffs_and_says_so(config):
    table = _Table(("medium", "qa 0.0-0.2: medium met quality bar, small did not"))
    plan = _plan(config, TaskProfile(complexity_score=0.1), table=table)
    assert plan.nodes[0].tier == "medium"
    assert plan.nodes[0].reason.startswith("routing table:")


def test_routing_table_without_entry_is_ignored(config):
    plan = _plan(config, TaskProfile(complexity_score=0.9), table=_Table(None))
    assert plan.nodes[0].tier == "large"


# --- tools (T-02.01): only built tools get a node -------------------------------------

WITH_CALC = {"generate", "check", "tool", "tool:calculator"}


def test_calculator_plan_is_tool_then_small_model_then_check(config):
    profile = TaskProfile(task="calc", needs_tool="calculator")
    plan = _plan(config, profile, available=WITH_CALC)
    assert _shape(plan) == ["tool", ("generate", "small"), "check"]
    assert plan.nodes[0].tool == "calculator"
    assert plan.nodes[1].deps == ["tool"]


def test_unbuilt_tool_skipped_even_when_tool_node_exists(config):
    plan = _plan(config, TaskProfile(needs_tool="web_search"), available=WITH_CALC)
    assert _shape(plan) == [("generate", "small"), "check"]
    assert any("'tool:web_search' not built yet" in r for r in plan.reasons)


def test_escalation_web_search_keeps_the_profile_tool(config):
    planner = Planner(config)
    profile = TaskProfile(
        task="calc", needs_tool="calculator", risk="high", needs_verification=True
    )
    first = planner.plan(profile, config.apps["support_bot"], None)
    plan = planner.escalate(profile, first, "small", {"web_search"}, "verifier wants evidence")
    tools = [(n.id, n.tool) for n in plan.nodes if n.type == "tool"]
    assert tools == [("tool", "calculator"), ("web_search", "web_search")]
    gen = next(n for n in plan.nodes if n.type == "generate")
    assert gen.deps == ["tool", "web_search"]
