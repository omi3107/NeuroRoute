"""LLM judge layer (T-01.07): called only when unsure, strict JSON, rules' signals win."""

import json

import pytest
from fastapi.testclient import TestClient

from neuroroute.config import EstimatorConfig
from neuroroute.cost import shadow_cost
from neuroroute.pipeline.estimator import Estimator
from neuroroute.pipeline.judge import JudgeLayer, merge, parse_judge_reply
from neuroroute.pipeline.types import NormalizedRequest, TaskProfile
from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

GOOD = {
    "task": "qa",
    "complexity_score": 0.55,
    "risk": "low",
    "needs_retrieval": False,
    "needs_tool": "none",
    "confidence": 0.8,
}
REQ = NormalizedRequest(app_id="support_bot", text="some unclear request", length=20, lang="en")
UNSURE = TaskProfile(
    complexity_score=0.1,
    estimator_confidence=0.4,
    reasons=["rules: task=qa, complexity 0.10 → easy"],
)


def _reply(**overrides) -> str:
    return json.dumps({**GOOD, **overrides})


# --- parsing ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        _reply(),
        f"```json\n{_reply()}\n```",  # fenced
        f"Here you go: {_reply(extra='ignored')}",  # prose + extra key
        f"{_reply()}\nNote: risk could be {{high}} if medical.",  # braces after the object
        f"```json\n{_reply()}\n```\n```json\n{_reply(complexity_score=0.9)}\n```",  # two: 1st
    ],
)
def test_parse_accepts_valid_json(text):
    assert parse_judge_reply(text).complexity_score == 0.55


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("I think it is easy.", "no JSON object"),
        ("{task: qa}", "invalid JSON"),
        (_reply(complexity_score=1.7), "complexity_score"),
        (_reply(risk="medium"), "risk"),
        (json.dumps({k: v for k, v in GOOD.items() if k != "confidence"}), "confidence"),
        (_reply(needs_tool="python"), "needs_tool"),
    ],
)
def test_parse_rejects_bad_replies(text, why):
    with pytest.raises(ValueError, match=why):
        parse_judge_reply(text)


# --- merge: rules' hard signals win --------------------------------------------------


def _merge(config, rules, **judge):
    return merge(rules, parse_judge_reply(_reply(**judge)), config, "judge-model")


def test_judge_sets_complexity_difficulty_confidence(config):
    p = _merge(config, UNSURE, complexity_score=0.8, confidence=0.9)
    assert (p.complexity_score, p.difficulty, p.estimator_confidence) == (0.8, "hard", 0.9)
    assert "LLM judge (judge-model): complexity 0.10 → 0.80 (hard)" in p.reasons[-1]


def test_rules_high_risk_cannot_be_lowered(config):
    rules = UNSURE.model_copy(update={"risk": "high", "needs_verification": True})
    p = _merge(config, rules, risk="low")
    assert (p.risk, p.needs_verification) == ("high", True)


def test_judge_can_raise_risk(config):
    p = _merge(config, UNSURE, risk="high")
    assert (p.risk, p.needs_verification) == ("high", True)
    assert "risk=high (judge) → needs_verification" in p.reasons


def test_rules_specific_task_and_tool_win(config):
    rules = UNSURE.model_copy(update={"task": "calc", "needs_tool": "calculator"})
    p = _merge(config, rules, task="qa", needs_tool="web_search")
    assert (p.task, p.needs_tool) == ("calc", "calculator")


def test_judge_fills_task_tool_retrieval_when_rules_had_none(config):
    p = _merge(config, UNSURE, task="code", needs_tool="web_search", needs_retrieval=True)
    assert (p.task, p.needs_code, p.needs_tool, p.needs_retrieval) == (
        "code",
        True,
        "web_search",
        True,
    )


def test_rules_retrieval_stays(config):
    rules = UNSURE.model_copy(update={"needs_retrieval": True})
    assert _merge(config, rules, needs_retrieval=False).needs_retrieval is True


# --- layer: called / not called / bad reply -------------------------------------------


async def test_not_called_when_rules_are_sure(config):
    reg = fake_registry(config)
    sure = UNSURE.model_copy(update={"estimator_confidence": 0.9})
    profile, steps = await JudgeLayer(config, reg).refine(REQ, sure)
    assert (profile, steps) == (sure, [])
    assert reg.model(config.tiers["small"]).calls == []


async def test_called_below_cutoff_and_step_has_cost_and_ms(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [FakeReply(_reply(), tokens_in=150, tokens_out=40)]})
    profile, (step,) = await JudgeLayer(config, reg).refine(REQ, UNSURE)

    assert profile.complexity_score == 0.55 and profile.estimator_confidence == 0.8
    assert "estimator confidence 0.40 < 0.60 → LLM judge" in profile.reasons
    assert (step.type, step.plan_index, step.model_id, step.error) == ("judge", -1, small, None)
    assert (step.tokens_in, step.tokens_out) == (150, 40)
    assert step.cost_usd_est == pytest.approx(shadow_cost(config, small, 150, 40).usd)
    assert step.ms >= 0
    sent = reg.model(small).calls[0]
    assert sent[-1].content == REQ.text and "Do NOT answer" in sent[0].content


@pytest.mark.parametrize("bad", ["not json at all", _reply(risk="maybe")])
async def test_bad_reply_keeps_rules_profile_and_says_why(config, bad):
    reg = fake_registry(config, {config.tiers["small"]: [bad]})
    profile, (step,) = await JudgeLayer(config, reg).refine(REQ, UNSURE)

    assert profile.complexity_score == UNSURE.complexity_score
    assert profile.estimator_confidence == UNSURE.estimator_confidence
    assert "judge bad reply" in profile.reasons[-1] and "kept rules profile" in profile.reasons[-1]
    assert step.error is not None and step.cost_usd_est > 0  # the call still cost tokens


async def test_provider_error_keeps_rules_profile(config):
    down = [config.tiers["small"], *config.fallbacks["helper"]]  # helper chain (D67)
    reg = fake_registry(config, {m: [RateLimited("429")] for m in down})
    profile, (step,) = await JudgeLayer(config, reg).refine(REQ, UNSURE)
    assert "judge call failed" in profile.reasons[-1]
    assert "429" in step.error and step.cost_usd_est == 0


async def test_unsure_after_judge_still_takes_safer_path(config):
    reg = fake_registry(
        config, {config.tiers["small"]: [_reply(complexity_score=0.1, confidence=0.3)]}
    )
    cfg = config.model_copy(update={"estimator": EstimatorConfig(unsure_below=0.95)})
    est = Estimator(cfg, layers=[JudgeLayer(cfg, reg)])
    profile, steps = await est.estimate(REQ)
    assert len(steps) == 1
    assert profile.difficulty == "medium"  # judge said easy but unsure -> raised
    assert "difficulty unclear (confidence 0.30)" in profile.reasons[-1]


# --- API ---------------------------------------------------------------------------------


def test_api_trace_shows_judge_step_and_totals_include_it(config):
    # Raise the cut-off so this plain question counts as "unsure" and the judge runs.
    unsure_cfg = config.model_copy(update={"estimator": EstimatorConfig(unsure_below=0.95)})
    small, medium = config.tiers["small"], config.tiers["medium"]
    reg = fake_registry(
        unsure_cfg,
        {
            small: [
                FakeReply(
                    _reply(complexity_score=0.5, confidence=0.97), tokens_in=100, tokens_out=30
                ),
            ],
            "gemini-3.5-flash-lite": ["Lyon"],  # second opinion (other family, D60)
            medium: ["Lyon"],
        },
    )
    app = no_db_app(unsure_cfg, reg)
    with TestClient(app) as client:
        body = client.post(
            "/v1/infer",
            json={"app_id": "ar_assistant", "text": "Which French city is famous for silk?"},
        ).json()

    trace = body["trace"]
    judge = trace["steps"][0]
    assert (judge["type"], judge["plan_index"]) == ("judge", -1)
    assert judge["cost_usd_est"] > 0
    assert trace["profile"]["complexity_score"] == 0.5
    assert trace["plans"][0]["nodes"][0]["tier"] == "medium"  # routed on the judge's score
    assert trace["totals"]["tokens"]["in"] == sum(s["tokens_in"] for s in trace["steps"])
    assert body["answer"] == "Lyon"


def test_api_bad_judge_json_never_breaks_request(config):
    unsure_cfg = config.model_copy(update={"estimator": EstimatorConfig(unsure_below=0.95)})
    small = config.tiers["small"]
    reg = fake_registry(unsure_cfg, {small: ["{oops}", "Paris"]}, default="Paris")
    app = no_db_app(unsure_cfg, reg)
    with TestClient(app) as client:
        r = client.post("/v1/infer", json={"app_id": "ar_assistant", "text": "Capital of France?"})

    assert r.status_code == 200
    assert r.json()["answer"] == "Paris"
    assert r.json()["trace"]["steps"][0]["error"].startswith("invalid JSON")
