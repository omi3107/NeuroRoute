"""Per-stage controller tests (T-01.06): rule table, ladder, budget + step stop."""

import pytest

from neuroroute.pipeline.controller import Controller, Rung, plan_rung
from neuroroute.pipeline.planner import Planner
from neuroroute.pipeline.types import (
    BudgetStop,
    Confidence,
    Replan,
    Stop,
    TaskProfile,
    Usage,
)

SPEC01 = {"generate", "verify", "check"}  # what the executor can run today
ALL = {"generate", "verify", "check", "retrieve", "tool", "vision", "doc_read"} | {
    "tool:calculator",
    "tool:web_search",
}
WITH_CALC = SPEC01 | {"tool", "tool:calculator"}  # T-02.01: no web search yet
PROFILE = TaskProfile(difficulty="medium", complexity_score=0.5)
FRESH = Usage(cost_usd_est=0.0, ms=10, steps=2, plans=1)


def _setup(config, available=SPEC01, profile=PROFILE, app="ar_assistant"):
    planner = Planner(config, available=available)
    plan = planner.plan(profile, config.apps[app], None)
    return Controller(config, planner), plan


def _conf(score=0.0, failed="disagreement", passed=False):
    return Confidence(score=score, failed_signal=failed, threshold=0.7, passed=passed)


def _decide(config, conf, available=SPEC01, plan=None, usage=FRESH, profile=PROFILE):
    ctrl, first = _setup(config, available, profile)
    return ctrl.decide(conf, profile, config.apps["ar_assistant"], plan or first, usage)


def test_passed_confidence_stops(config):
    d = _decide(config, _conf(0.9, None, passed=True))
    assert isinstance(d, Stop) and "≥" in d.reason


# --- rule table ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("failed", "available", "rung", "says"),
    [
        ("disagreement", SPEC01, "large", "models disagree → bigger model medium → large"),
        ("grounding_failed", ALL, "medium+retrieve", "retrieved again"),
        ("tool_disagreement", ALL, "medium", "rerun the tool"),
        ("verifier_low", ALL, "medium+web_search", "add web search"),
        # unbuilt node -> rule falls through to the default ladder (medium -> large)
        ("grounding_failed", SPEC01, "large", "'retrieve' not built yet → "),
        ("tool_disagreement", SPEC01, "large", "'tool' not built yet → "),
        ("verifier_low", SPEC01, "large", "not built yet → "),
        ("verifier_low", WITH_CALC, "large", "web search) not built yet → "),
        ("tool_disagreement", WITH_CALC, "medium", "rerun the tool"),
        # no specific cause -> default ladder
        ("low_logprobs", SPEC01, "large", "default ladder: medium → large"),
        ("no_signal", SPEC01, "large", "default ladder"),
        ("no_check", SPEC01, "large", "default ladder"),
    ],
)
def test_rule_table(config, failed, available, rung, says):
    d = _decide(config, _conf(failed=failed), available)
    assert isinstance(d, Replan)
    assert str(plan_rung(d.plan)) == rung
    assert says in d.reason


def test_ladder_skips_rungs_needing_unbuilt_nodes(config):
    small_profile = TaskProfile(difficulty="easy", complexity_score=0.1)
    d = _decide(config, _conf(failed="no_signal"), profile=small_profile)
    assert str(plan_rung(d.plan)) == "medium"  # small -> medium
    # medium: next rung medium+retrieve needs retrieve (not built) -> large
    d2 = _decide(config, _conf(failed="no_signal"), plan=d.plan, profile=small_profile)
    assert str(plan_rung(d2.plan)) == "large"
    assert "ladder step medium+retrieve needs 'retrieve' (not built yet)" in d2.reason


def test_ladder_with_retrieve_built_uses_it(config):
    d = _decide(config, _conf(failed="no_signal"), available=ALL)
    assert str(plan_rung(d.plan)) == "medium+retrieve"


def test_disagreement_on_large_climbs_to_large_plus_verify(config):
    hard = TaskProfile(difficulty="hard", complexity_score=0.9)
    d = _decide(config, _conf(), profile=hard)
    assert isinstance(d, Replan)
    assert str(plan_rung(d.plan)) == "large+verify"
    assert "already on the large model" in d.reason
    assert [n.type for n in d.plan.nodes] == ["generate", "verify", "check"]


def test_nothing_stronger_left_stops_with_reason(config):
    risky_hard = TaskProfile(
        difficulty="hard", complexity_score=0.9, risk="high", needs_verification=True
    )
    d = _decide(config, _conf(), profile=risky_hard)  # already large+verify
    assert isinstance(d, Stop)
    assert "no stronger plan left" in d.reason


def test_escalated_plan_keeps_budget_and_profile_nodes(config):
    risky = TaskProfile(
        difficulty="medium", complexity_score=0.5, risk="high", needs_verification=True
    )
    ctrl, first = _setup(config, profile=risky)
    d = ctrl.decide(_conf(), risky, config.apps["ar_assistant"], first, FRESH)
    assert d.plan.budget == first.budget
    assert "verify" in [n.type for n in d.plan.nodes]  # risk still needs verify
    assert d.plan.nodes[0].reason == d.reason  # the generate node says why it changed


# --- budget / step limit ----------------------------------------------------------


@pytest.mark.parametrize(
    ("usage", "says"),
    [
        (Usage(plans=4), "tried 4 plans (max 4)"),
        (Usage(plans=1, cost_usd_est=1.0), "spent $"),
        (Usage(plans=1, ms=10**7), "ms budget"),
    ],
)
def test_budget_or_step_limit_stops(config, usage, says):
    d = _decide(config, _conf(), usage=usage)
    assert isinstance(d, BudgetStop)
    assert says in d.reason


def test_passed_wins_over_budget(config):
    d = _decide(config, _conf(0.9, None, passed=True), usage=Usage(plans=99, cost_usd_est=9))
    assert isinstance(d, Stop)


def test_decide_is_pure(config):
    a = _decide(config, _conf())
    b = _decide(config, _conf())
    assert a == b


# --- ladder parsing ---------------------------------------------------------------


@pytest.mark.parametrize("bad", ["huge", "small+magic", ""])
def test_bad_ladder_step_rejected(bad):
    with pytest.raises(ValueError, match="bad ladder step"):
        Rung.parse(bad)


def test_config_ladder_parses(config):
    assert [str(Rung.parse(r)) for r in config.ladder] == [
        "small",
        "medium",
        "medium+retrieve",
        "large",
        "large+verify",
    ]


# --- D64: a very unsure answer may overrun the budget (bounded) ---------------


def _budget_of(config):
    _, plan = _setup(config)
    return plan.budget


def test_below_quality_floor_escalates_past_the_budget(config):
    b = _budget_of(config)
    over = Usage(plans=1, cost_usd_est=b.max_cost_usd * 1.5, ms=round(b.max_ms * 1.5))
    d = _decide(config, _conf(0.1, "unsure"), usage=over)
    assert isinstance(d, Replan)
    assert "below quality floor" in d.reason


def test_above_floor_still_stops_at_the_cost_budget(config):
    """D79: money is a hard limit for an answer above the quality floor."""
    b = _budget_of(config)
    over = Usage(plans=1, cost_usd_est=b.max_cost_usd * 1.5)
    d = _decide(config, _conf(0.6, "unsure"), usage=over)
    assert isinstance(d, BudgetStop) and "budget" in d.reason and "$" in d.reason


def test_failing_answer_may_run_past_the_time_budget(config):
    """D79: time is a target. A 0.6 answer (above the 0.5 floor, below the 0.7
    pass mark) at 1.5x the time budget escalates instead of stopping."""
    b = _budget_of(config)
    over = Usage(plans=1, ms=round(b.max_ms * 1.5))
    d = _decide(config, _conf(0.6, "unsure"), usage=over)
    assert isinstance(d, Replan)
    assert "over time budget allowed" in d.reason
    assert "cost budget" not in d.reason


def test_failing_answer_time_overrun_is_capped(config):
    b = _budget_of(config)
    cap = config.auto_budget.overrun_cap
    d = _decide(config, _conf(0.6, "unsure"), usage=Usage(plans=1, ms=round(b.max_ms * cap)))
    assert isinstance(d, BudgetStop) and "ms budget" in d.reason and f"{cap:g}×" in d.reason


def test_within_budget_has_no_overrun_note(config):
    d = _decide(config, _conf(0.6, "unsure"), usage=Usage(plans=1, ms=1))
    assert isinstance(d, Replan) and "allowed" not in d.reason


@pytest.mark.parametrize("field", ["cost", "ms"])
def test_overrun_is_capped(config, field):
    b = _budget_of(config)
    cap = config.auto_budget.overrun_cap
    usage = (
        Usage(plans=1, cost_usd_est=b.max_cost_usd * cap)
        if field == "cost"
        else Usage(plans=1, ms=round(b.max_ms * cap))
    )
    d = _decide(config, _conf(0.05, "unsure"), usage=usage)
    assert isinstance(d, BudgetStop) and f"{cap:g}×" in d.reason


def test_step_limit_is_never_overrun(config):
    d = _decide(config, _conf(0.0, "unsure"), usage=Usage(plans=4))
    assert isinstance(d, BudgetStop) and "tried 4 plans" in d.reason


# --- D67 smoke: no answer yet -> the budget never ends the request -------------


@pytest.mark.parametrize("usage", [Usage(plans=1, ms=10**7), Usage(plans=1, cost_usd_est=1.0)])
def test_no_answer_yet_escalates_past_the_budget(config, usage):
    """Smoke run (6 Dec): a slow empty first try used the easy budget, so the
    request failed with no answer while stronger plans were left."""
    ctrl, plan = _setup(config)
    d = ctrl.decide(_conf(failed="no_check"), PROFILE, config.apps["ar_assistant"], plan,
                    usage, has_answer=False)  # fmt: skip
    assert isinstance(d, Replan)
    assert "no answer yet" in d.reason


def test_no_answer_yet_still_stops_at_max_steps(config):
    ctrl, plan = _setup(config)
    d = ctrl.decide(_conf(failed="no_check"), PROFILE, config.apps["ar_assistant"], plan,
                    Usage(plans=4, ms=10**7), has_answer=False)  # fmt: skip
    assert isinstance(d, BudgetStop)


# --- live 7 Dec: Raymond age problem (verifier said wrong, budget stopped it) --------

CALC = TaskProfile(difficulty="easy", complexity_score=0.18, task="calc")


def test_verifier_low_on_calc_goes_to_bigger_model_not_web_search(config):
    d = _decide(config, _conf(0.81, "verifier_low"), available=ALL, profile=CALC)
    assert isinstance(d, Replan) and "bigger model" in d.reason
    assert "web_search" not in str(plan_rung(d.plan))


def test_verifier_low_escalates_past_time_budget_but_not_cost(config):
    ctrl, plan = _setup(config, ALL, CALC)
    slow = Usage(cost_usd_est=0.0, ms=plan.budget.max_ms * 3, steps=4, plans=1)
    d = ctrl.decide(_conf(0.81, "verifier_low"), CALC, config.apps["ar_assistant"], plan, slow)
    assert isinstance(d, Replan) and "verifier says wrong" in d.reason
    other = ctrl.decide(_conf(0.81, "disagreement"), CALC, config.apps["ar_assistant"], plan, slow)
    assert isinstance(other, BudgetStop)
    broke = Usage(cost_usd_est=plan.budget.max_cost_usd * 3, ms=slow.ms, steps=4, plans=1)
    d = ctrl.decide(_conf(0.81, "verifier_low"), CALC, config.apps["ar_assistant"], plan, broke)
    assert isinstance(d, BudgetStop)
