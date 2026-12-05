"""D64: a reply that dodges the question ("which product do you mean?", "I don't
have that information") must fail the confidence check and escalate.

Run #1 diagnosis: such replies scored 0.9 (the second opinion, also without the
app's docs, dodged too, so the two "agreed"). That made NeuroRoute return
non-answers and was the largest part of its calibration error (ECE 0.30)."""

import pytest

from neuroroute.pipeline.confidence import ConfidenceChecker, is_non_answer
from neuroroute.pipeline.types import TaskProfile
from neuroroute.providers.registry import fake_registry
from tests.test_confidence import LITE, MEDIUM_PROFILE, _gen_step
from tests.test_controller import ALL, PROFILE, _conf, _setup

NON_ANSWERS = [
    "I do not have the specific pricing information for the BrightPath XR program.",
    "To give you an accurate answer, I need to know which certificate you are referring to.",
    "You didn't specify which headset you are referring to! Please provide the brand.",
    "I don't have access to your specific textbook. Please tell me the name of the program.",
    "Could you clarify which lesson you mean?",
    "I'm not able to find which course you are asking about.",
]
REAL_ANSWERS = [
    "Cool the burn under cool running water for 20 minutes.",
    "No. Use the measuring syringe that comes with the medicine, never a kitchen spoon.",
    "The fee is Rs 4,999. If you need anything else, please tell me.",  # polite tail is fine
    "Blending means joining sounds into a word: c - a - t makes cat.",
    "Paris.",
]


@pytest.mark.parametrize("text", NON_ANSWERS)
def test_non_answers_detected(text):
    assert is_non_answer(text)


@pytest.mark.parametrize("text", REAL_ANSWERS)
def test_real_answers_not_flagged(text):
    assert not is_non_answer(text)


def test_only_the_opening_counts():
    """A full answer that later says 'I don't have your model number' is an answer."""
    long = "Cool the burn under running water for 20 minutes. " * 6
    assert not is_non_answer(long + "I do not have your exact device details.")


async def test_non_answer_fails_check_even_when_second_opinion_agrees(config):
    medium = config.tiers["medium"]
    dodge = "I need to know which headset you are referring to."
    reg = fake_registry(config, {LITE: [dodge, "YES"]})
    conf = (await ConfidenceChecker(config, reg).check(
        "What does ER-502 mean?", dodge, [_gen_step(medium)], MEDIUM_PROFILE,
        config.apps["ar_assistant"],
    ))[0]  # fmt: skip
    assert conf.signals["answered"] == 0.0
    assert conf.failed_signal == "non_answer" and not conf.passed


async def test_chat_replies_are_not_judged_as_non_answers(config):
    medium = config.tiers["medium"]
    reply = "Hi! Please tell me what you need help with."
    reg = fake_registry(config, {LITE: [reply]})
    chat = TaskProfile(task="chat", estimator_confidence=0.9)
    conf, _ = await ConfidenceChecker(config, reg).check(
        "hello", reply, [_gen_step(medium)], chat, config.apps["ar_assistant"]
    )
    assert "answered" not in conf.signals


def test_controller_sends_non_answer_to_a_bigger_model(config):
    ctrl, plan = _setup(config, available=ALL, profile=PROFILE)
    d = ctrl.decide(_conf(failed="non_answer"), PROFILE, config.apps["ar_assistant"], plan,
                    _fresh())  # fmt: skip
    assert d.kind == "replan" and "didn't answer" in d.reason
    gen = next(n for n in d.plan.nodes if n.type == "generate")
    assert gen.tier == "large"  # medium profile -> next tier up


def _fresh():
    from tests.test_controller import FRESH

    return FRESH
