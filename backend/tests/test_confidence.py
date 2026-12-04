"""Per-stage tests for the confidence check (T-01.05): combiner, compare, checker."""

import pytest

from neuroroute.pipeline.confidence import (
    ConfidenceChecker,
    combine,
    short_answers_agree,
    threshold,
)
from neuroroute.pipeline.models import other_family
from neuroroute.pipeline.types import StepResult, TaskProfile
from neuroroute.providers.base import Timeout
from neuroroute.providers.registry import fake_registry

MEDIUM_PROFILE = TaskProfile(difficulty="medium", complexity_score=0.5)

# --- combiner ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("signals", "score", "failed"),
    [
        ({"agreement": 1.0}, 1.0, None),
        ({"agreement": 0.0}, 0.0, "disagreement"),
        ({"agreement": 1.0, "verifier": 0.9}, 0.9625, None),
        ({"agreement": 0.0, "verifier": 0.9}, 0.338, "disagreement"),
        ({"agreement": 1.0, "verifier": 0.2}, 0.7, "verifier_low"),
        ({"agreement": 1.0, "logprobs": 0.4}, 0.9, "low_logprobs"),
        ({"prior": 0.9}, 0.9, None),
        ({"agreement": 1.0, "tool_agreement": 0.0}, 0.625, "tool_disagreement"),
        ({"agreement": 1.0, "grounding": 0.1}, 0.6625, "grounding_failed"),
    ],
)
def test_combine(signals, score, failed):
    c = combine(signals, 0.7)
    assert c.score == pytest.approx(score, abs=0.001)
    assert c.failed_signal == failed
    assert c.signals == signals
    assert c.passed is (c.score >= 0.7)


def test_combine_without_signals_is_unsure_and_says_so():
    c = combine({}, 0.7)
    assert (c.score, c.failed_signal, c.passed) == (0.5, "no_signal", False)


def test_confidence_is_labelled_reliability_score():
    c = combine({"agreement": 1.0}, 0.7)
    assert c.kind == "reliability_score"
    assert "not a probability" in c.note


@pytest.mark.parametrize(
    ("risk", "app", "expected"),
    [
        ("low", "ar_assistant", 0.70),  # app bar 0.70 = low threshold
        ("low", "support_bot", 0.75),  # app bar stricter
        ("high", "support_bot", 0.85),  # risk threshold stricter
        ("low", "venturexr_tutor", 0.85),  # kids' app: strict bar
    ],
)
def test_threshold_is_stricter_of_risk_and_app(config, risk, app, expected):
    assert threshold(config, TaskProfile(risk=risk), config.apps[app]) == expected


# --- cheap compare -------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b", "agree"),
    [
        ("4", "The answer is 4.", True),
        ("Paris.", "paris", True),
        ("Paris", "It is Paris", True),
        ("Paris", "Lyon", False),
        ("4", "5", False),
        ("Yes", "No", False),
    ],
)
def test_short_answers_agree(a, b, agree):
    assert short_answers_agree(a, b) is agree


def test_second_opinion_is_other_family(config):
    small, medium, large = (config.tiers[t] for t in ("small", "medium", "large"))
    fam = lambda mid: config.model(mid).family  # noqa: E731
    for gen in (small, medium, large):
        assert fam(other_family(config, gen, "cheapest").id) != fam(gen)
        assert fam(other_family(config, gen, "strongest").id) != fam(gen)
    assert other_family(config, small, "strongest").id == large  # gemini -> gpt-oss-120b


# --- checker with fake models ----------------------------------------------------


def _gen_step(model_id, logprob_avg=None):
    return StepResult(
        node_id="generate", type="generate", output="x", model_id=model_id, logprob_avg=logprob_avg
    )


async def _check(config, reg, answer, steps, profile=MEDIUM_PROFILE, app="ar_assistant"):
    checker = ConfidenceChecker(config, reg)
    return await checker.check("Q?", answer, steps, profile, config.apps[app])


async def test_agreeing_second_opinion_scores_high(config):
    medium, small = config.tiers["medium"], config.tiers["small"]
    reg = fake_registry(config, {small: ["Paris."]})
    conf, calls = await _check(config, reg, "Paris", [_gen_step(medium)])
    assert conf.signals == {"agreement": 1.0}
    assert conf.passed and conf.failed_signal is None
    assert conf.details["second_opinion_model"] == small  # other family
    assert conf.details["compare"] == "words"
    assert [c.model_id for c in calls] == [small]


async def test_disagreeing_second_opinion_scores_low(config):
    medium, small = config.tiers["medium"], config.tiers["small"]
    reg = fake_registry(config, {small: ["Lyon."]})
    conf, _ = await _check(config, reg, "Paris", [_gen_step(medium)])
    assert conf.score == 0.0
    assert conf.failed_signal == "disagreement"
    assert not conf.passed


@pytest.mark.parametrize(("verdict", "agreement"), [("YES", 1.0), ("NO", 0.0)])
async def test_long_answers_use_small_llm_same_meaning(config, verdict, agreement):
    large, small, medium = config.tiers["large"], config.tiers["small"], config.tiers["medium"]
    long_a = "Photosynthesis turns light, water and carbon dioxide into sugar and oxygen in plants."
    long_b = (
        "Plants use sunlight to make glucose from CO2 and water, releasing oxygen as a by-product."
    )
    # gen = large (gpt-oss) -> second opinion = cheapest gemini = small; judge = small too
    reg = fake_registry(config, {small: [long_b, verdict]})
    conf, calls = await _check(config, reg, long_a, [_gen_step(large)])
    assert conf.signals["agreement"] == agreement
    assert conf.details["compare"] == "llm_same_meaning"
    assert len(calls) == 2
    assert medium not in [c.model_id for c in calls]


async def test_unclear_same_meaning_reply_drops_signal(config):
    large, small = config.tiers["large"], config.tiers["small"]
    reg = fake_registry(config, {small: ["a long different answer " * 4, "maybe?"]})
    conf, _ = await _check(config, reg, "some long answer here " * 4, [_gen_step(large)])
    assert "agreement" not in conf.signals
    assert "compare_error" in conf.details
    assert conf.failed_signal == "no_signal"


async def test_easy_low_risk_skips_second_model(config):
    reg = fake_registry(config)
    profile = TaskProfile(difficulty="easy", estimator_confidence=0.9)
    conf, calls = await _check(config, reg, "4", [_gen_step(config.tiers["small"])], profile)
    assert calls == []
    assert conf.signals == {"prior": 0.9}
    assert conf.details["second_opinion"].startswith("skipped")


async def test_easy_but_unsure_does_not_skip(config):
    reg = fake_registry(config, {config.tiers["medium"]: ["4"]})
    profile = TaskProfile(difficulty="easy", estimator_confidence=0.4)
    _, calls = await _check(config, reg, "4", [_gen_step(config.tiers["small"])], profile)
    assert len(calls) == 1


async def test_verifier_and_logprobs_signals_used(config):
    medium, small = config.tiers["medium"], config.tiers["small"]
    reg = fake_registry(config, {small: ["Paris"]})
    verify = StepResult(node_id="verify", type="verify", output={"score": 0.3, "reason": "weak"})
    steps = [_gen_step(medium, logprob_avg=-0.05), verify]
    conf, _ = await _check(config, reg, "Paris", steps)
    assert conf.signals["verifier"] == 0.3
    assert conf.signals["logprobs"] == pytest.approx(0.951, abs=0.001)
    assert conf.failed_signal == "verifier_low"


async def test_verify_from_an_earlier_answer_is_ignored(config):
    medium, small = config.tiers["medium"], config.tiers["small"]
    reg = fake_registry(config, {small: ["Paris"]})
    old_verify = StepResult(node_id="verify", type="verify", output={"score": 0.1})
    conf, _ = await _check(config, reg, "Paris", [old_verify, _gen_step(medium)])
    assert "verifier" not in conf.signals


async def test_second_opinion_failure_is_reported_not_raised(config):
    medium, small = config.tiers["medium"], config.tiers["small"]
    reg = fake_registry(config, {small: [Timeout("slow")]})
    conf, _ = await _check(config, reg, "Paris", [_gen_step(medium)])
    assert "slow" in conf.details["second_opinion_error"]
    assert conf.failed_signal == "no_signal"


async def test_short_paraphrases_go_to_llm_not_word_compare(config):
    small, medium = config.tiers["small"], config.tiers["medium"]
    # 2nd opinion = gemini (small); judge = small too
    reg = fake_registry(config, {small: ["Yes, at normal doses it is considered safe.", "YES"]})
    a = "Paracetamol is generally considered safe in pregnancy at normal doses."
    conf, calls = await _check(config, reg, a, [_gen_step(medium)])
    assert conf.details["compare"] == "llm_same_meaning"
    assert conf.signals["agreement"] == 1.0
    assert len(calls) == 2
