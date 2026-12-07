"""Per-stage tests for the confidence check (T-01.05): combiner, compare, checker."""

import pytest

from neuroroute.pipeline.confidence import (
    GROUNDED_SKIP_SECOND,
    ConfidenceChecker,
    cited_numbers,
    combine,
    short_answers_agree,
    threshold,
    tool_agrees,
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
        # tool agreement weighs as much as the estimator prior (T-02.01): exact beats opinion
        ({"agreement": 1.0, "tool_agreement": 0.0}, 0.333, "tool_disagreement"),
        ({"prior": 0.95, "tool_agreement": 0.0}, 0.475, "tool_disagreement"),
        ({"prior": 0.9, "tool_agreement": 1.0}, 0.95, None),
        ({"agreement": 1.0, "grounding": 0.1}, 0.4, "grounding_failed"),  # D41: fails alone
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
        ("high", "support_bot", 0.80),  # risk threshold stricter (tuned, D79)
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


LITE = "gemini-3.5-flash-lite"  # cheapest checker outside gpt-oss (Gemma is not a checker, D60)


def _gen_step(model_id, logprob_avg=None):
    return StepResult(
        node_id="generate", type="generate", output="x", model_id=model_id, logprob_avg=logprob_avg
    )


async def _check(config, reg, answer, steps, profile=MEDIUM_PROFILE, app="ar_assistant"):
    checker = ConfidenceChecker(config, reg)
    return await checker.check("Q?", answer, steps, profile, config.apps[app])


async def test_agreeing_second_opinion_scores_high(config):
    medium, small = config.tiers["medium"], LITE  # second opinion: other family (D60)
    reg = fake_registry(config, {small: ["Paris."]})
    conf, calls = await _check(config, reg, "Paris", [_gen_step(medium)])
    assert conf.signals == {"agreement": 1.0}
    assert conf.passed and conf.failed_signal is None
    assert conf.details["second_opinion_model"] == small  # other family
    assert conf.details["compare"] == "words"
    assert [c.model_id for c in calls] == [small]


async def test_disagreeing_second_opinion_scores_low(config):
    medium, small = config.tiers["medium"], LITE
    reg = fake_registry(config, {small: ["Lyon."]})
    conf, _ = await _check(config, reg, "Paris", [_gen_step(medium)])
    assert conf.score == 0.0
    assert conf.failed_signal == "disagreement"
    assert not conf.passed


@pytest.mark.parametrize(("verdict", "agreement"), [("YES", 1.0), ("NO", 0.0)])
async def test_long_answers_use_small_llm_same_meaning(config, verdict, agreement):
    large, medium = config.tiers["large"], config.tiers["medium"]
    long_a = "Photosynthesis turns light, water and carbon dioxide into sugar and oxygen in plants."
    long_b = (
        "Plants use sunlight to make glucose from CO2 and water, releasing oxygen as a by-product."
    )
    # gen = large (gpt-oss) -> second opinion = flash-lite (other family); the
    # same-meaning judge = helper model (= small tier in the test config, D60)
    reg = fake_registry(config, {LITE: [long_b], config.helper: [verdict]})
    conf, calls = await _check(config, reg, long_a, [_gen_step(large)])
    assert conf.signals["agreement"] == agreement
    assert conf.details["compare"] == "llm_same_meaning"
    assert len(calls) == 2
    assert medium not in [c.model_id for c in calls]


async def test_unclear_same_meaning_reply_drops_signal(config):
    large = config.tiers["large"]
    reg = fake_registry(config, {LITE: ["a long different answer " * 4], config.helper: ["maybe?"]})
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
    medium, small = config.tiers["medium"], LITE
    reg = fake_registry(config, {small: ["Paris"]})
    verify = StepResult(node_id="verify", type="verify", output={"score": 0.3, "reason": "weak"})
    steps = [_gen_step(medium, logprob_avg=-0.05), verify]
    conf, _ = await _check(config, reg, "Paris", steps)
    assert conf.signals["verifier"] == 0.3
    assert conf.signals["logprobs"] == pytest.approx(0.951, abs=0.001)
    assert conf.failed_signal == "verifier_low"


async def test_verify_from_an_earlier_answer_is_ignored(config):
    medium, small = config.tiers["medium"], LITE
    reg = fake_registry(config, {small: ["Paris"]})
    old_verify = StepResult(node_id="verify", type="verify", output={"score": 0.1})
    conf, _ = await _check(config, reg, "Paris", [old_verify, _gen_step(medium)])
    assert "verifier" not in conf.signals


async def test_second_opinion_failure_is_reported_not_raised(config):
    medium, small = config.tiers["medium"], LITE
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


# --- tool agreement (T-02.01) -------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "value", "agree"),
    [
        ("17% of 2,340 is 397.8.", 397.8, True),
        ("The answer is 397.80", 397.8, True),
        ("It's about 398.", 397.8, False),  # rounded to a whole number: not the exact result
        ("1/3 ≈ 0.33", 1 / 3, True),  # rounded to the decimals shown
        ("12 * 7 = 84", 84, True),
        ("12 * 7 = 74", 84, False),
        ("-2", -2, True),
        ("2^70 = 1,180,591,620,717,411,303,424", 2.0**70, True),
        ("I can't work that out.", 5, False),  # no number at all
        # number formats a model may use
        ("The answer is −2.", -2, True),  # unicode minus
        ("That's ₹2,34,000.", 234000, True),  # Indian grouping
        ("It costs $397.80", 397.8, True),
        ("About 1.18e21", 2.0**70, True),  # scientific: rounded to the digits shown
        ("About 1.18E+21", 2.0**70, True),
        ("About 1.5e21", 2.0**70, False),
        ("The result is 0.125.", 0.125, True),  # sentence full stop
        ("Rs.500", 500, True),
        ("v2", 2, False),  # part of a word, not a number
    ],
)
def test_tool_agrees(answer, value, agree):
    assert tool_agrees(answer, value) is agree


def _calc_step(value, plan_index=0, error=None):
    result = None if error else {"expression": "e", "value": value, "text": str(value)}
    return StepResult(
        plan_index=plan_index,
        node_id="tool",
        type="tool",
        output={"tool": "calculator", "input": "e", "result": result, "extracted_by": "rules"},
        error=error,
    )


EASY_CALC = TaskProfile(task="calc", needs_tool="calculator", estimator_confidence=0.9)


async def test_tool_agreement_raises_confidence(config):
    small = config.tiers["small"]
    steps = [_calc_step(397.8), _gen_step(small)]
    conf, _ = await _check(config, fake_registry(config), "It is 397.8.", steps, EASY_CALC)
    assert conf.signals == {"prior": 0.9, "tool_agreement": 1.0}
    assert conf.passed and conf.score > 0.9
    assert conf.details["tool_value"] == 397.8


async def test_tool_disagreement_fails_check(config):
    small = config.tiers["small"]
    steps = [_calc_step(397.8), _gen_step(small)]
    conf, _ = await _check(config, fake_registry(config), "It is 398.", steps, EASY_CALC)
    assert conf.signals["tool_agreement"] == 0.0
    assert conf.failed_signal == "tool_disagreement"
    assert not conf.passed


async def test_tool_from_earlier_plan_or_failed_tool_gives_no_signal(config):
    small = config.tiers["small"]
    old = _calc_step(5, plan_index=0)
    gen = _gen_step(small).model_copy(update={"plan_index": 1})
    conf, _ = await _check(config, fake_registry(config), "4", [old, gen], EASY_CALC)
    assert "tool_agreement" not in conf.signals
    failed = [_calc_step(0, error="calculator: bad"), _gen_step(small)]
    conf, _ = await _check(config, fake_registry(config), "4", failed, EASY_CALC)
    assert "tool_agreement" not in conf.signals


# --- citations: the answer may only cite web sources that exist (T-02.02 follow-up)


@pytest.mark.parametrize(
    ("answer", "cited"),
    [
        ("It landed on Friday [1].", {1}),
        ("Yes [1][2], and also [3].", {1, 2, 3}),
        ("See [1, 3] and [2,4].", {1, 2, 3, 4}),
        ("No citations here.", set()),
        ("A list [a] or [ ] or [1.5] is not a citation.", set()),
    ],
)
def test_cited_numbers(answer, cited):
    assert cited_numbers(answer) == cited


def _search_step(n_sources, plan_index=0):
    sources = [{"n": i, "title": "t", "url": f"https://e.org/{i}", "snippet": "s"}
               for i in range(1, n_sources + 1)]  # fmt: skip
    return StepResult(
        plan_index=plan_index,
        node_id="tool",
        type="tool",
        output={"tool": "web_search", "input": "q", "result": {"results": sources},
                "sources": sources, "error": None},
    )  # fmt: skip


EASY_WEB = TaskProfile(task="qa", needs_tool="web_search", estimator_confidence=0.9)


@pytest.mark.parametrize(
    ("answer", "signal"),
    [
        ("It landed on Friday [1] after a delay [2].", 1.0),
        ("It landed on Friday [3].", 0.0),  # only 2 sources: [3] is made up
        ("It landed on Friday [0].", 0.0),
    ],
)
async def test_citation_signal(config, answer, signal):
    steps = [_search_step(2), _gen_step(config.tiers["small"])]
    conf, _ = await _check(config, fake_registry(config), answer, steps, EASY_WEB)
    assert conf.signals["citations"] == signal
    if signal == 0.0:
        assert conf.failed_signal == "bad_citation"
        assert not conf.passed
        assert conf.details["bad_citations"] == sorted(cited_numbers(answer) - {1, 2})


async def test_no_citation_signal_without_sources_or_citations(config):
    small = config.tiers["small"]
    no_cite = [_search_step(2), _gen_step(small)]
    conf, _ = await _check(config, fake_registry(config), "Friday.", no_cite, EASY_WEB)
    assert "citations" not in conf.signals  # citing nothing is allowed
    old_plan = [_search_step(2, plan_index=1), _gen_step(small)]
    conf, _ = await _check(config, fake_registry(config), "Friday [5].", old_plan, EASY_WEB)
    assert "citations" not in conf.signals  # sources from another plan don't count


# --- D70: kids' app (verify every answer): easy items trust the verifier ------

KIDS_EASY = TaskProfile(difficulty="easy", estimator_confidence=0.9, needs_verification=True)


def _verify(score: float) -> StepResult:
    return StepResult(node_id="verify", type="verify", output={"score": score, "reason": "ok"})


async def test_verified_easy_low_risk_skips_second_model(config):
    reg = fake_registry(config)
    steps = [_gen_step(config.tiers["small"]), _verify(0.9)]
    conf, calls = await _check(config, reg, "4", steps, KIDS_EASY)
    assert calls == []
    assert conf.signals == {"verifier": 0.9} and conf.passed  # no prior: grade stands alone
    assert "verifier graded it" in conf.details["second_opinion"]


async def test_low_verifier_grade_still_fails_without_second_model(config):
    reg = fake_registry(config)
    steps = [_gen_step(config.tiers["small"]), _verify(0.1)]
    conf, calls = await _check(config, reg, "4", steps, KIDS_EASY)
    assert calls == [] and conf.failed_signal == "verifier_low" and not conf.passed


@pytest.mark.parametrize(
    "profile",
    [
        KIDS_EASY.model_copy(update={"risk": "high"}),  # risky: both checks
        KIDS_EASY.model_copy(update={"difficulty": "medium"}),
        KIDS_EASY.model_copy(update={"estimator_confidence": 0.4}),  # estimator unsure
    ],
)
async def test_verified_but_not_easy_safe_sure_keeps_second_model(config, profile):
    reg = fake_registry(config, {config.tiers["medium"]: ["4"]})
    steps = [_gen_step(config.tiers["small"]), _verify(0.9)]
    _, calls = await _check(config, reg, "4", steps, profile)
    assert len(calls) == 1


async def test_verify_failed_keeps_second_model(config):
    """No grade (verify errored) → nothing to trust, so the 2nd model still runs."""
    reg = fake_registry(config, {config.tiers["medium"]: ["4"]})
    broken = StepResult(node_id="verify", type="verify", output=None, error="timeout")
    _, calls = await _check(config, reg, "4", [_gen_step(config.tiers["small"]), broken], KIDS_EASY)
    assert len(calls) == 1


# --- D84: skip the 2nd opinion when exact evidence already backs the answer ----


def _retrieve_step(plan_index=0):
    src = {"title": "Phonics", "section": "Blending", "text": "Blend c-a-t into cat."}
    out = {"node": "retrieve", "sources": [src]}
    return StepResult(plan_index=plan_index, node_id="retrieve", type="retrieve", output=out)


async def test_tool_agreement_skips_second_opinion(config):
    """test2: second opinions + same-meaning helpers were 56% of NeuroRoute's cost."""
    small = config.tiers["small"]
    reg = fake_registry(config, default=None)  # any model call would fail the test
    steps = [_calc_step(397.8), _gen_step(small)]
    conf, calls = await _check(config, reg, "It is 397.8.", steps, MEDIUM_PROFILE)
    assert calls == [] and conf.signals == {"tool_agreement": 1.0} and conf.passed
    assert conf.details["second_opinion"] == "skipped: calculator agrees (D84)"


async def test_tool_disagreement_still_asks_second_opinion(config):
    small = config.tiers["small"]
    second = other_family(config, small, "cheapest").id
    reg = fake_registry(config, {second: ["398"]})
    steps = [_calc_step(397.8), _gen_step(small)]
    _, calls = await _check(config, reg, "It is 398.", steps, MEDIUM_PROFILE)
    assert second in [c.model_id for c in calls]


@pytest.mark.parametrize(("verdict", "asks_second"), [("1: YES", False), ("1: NO", True)])
async def test_grounded_answer_skips_second_opinion(config, verdict, asks_second):
    """A 2nd model without the docs can't judge an answer the docs fully support."""
    small = config.tiers["small"]
    second = other_family(config, small, "cheapest").id
    reg = fake_registry(config, {config.helper: [verdict], second: ["Blend the sounds."]})
    steps = [_retrieve_step(), _gen_step(small)]
    conf, calls = await _check(config, reg, "Blend c-a-t into cat [1].", steps)
    assert (second in [c.model_id for c in calls]) is asks_second
    if not asks_second:
        assert conf.details["second_opinion"] == "skipped: docs support every claim (D84)"


async def test_second_opinion_asks_for_a_short_final_answer(config):
    medium = config.tiers["medium"]
    reg = fake_registry(config, {LITE: ["Paris."]})
    await _check(config, reg, "Paris", [_gen_step(medium)])
    system = reg.model(LITE).calls[0][0].content
    assert "final answer" in system.lower()


@pytest.mark.parametrize(
    ("signals", "skips"),
    [
        ({"grounding": GROUNDED_SKIP_SECOND}, True),  # boundary: at the mark skips
        ({"grounding": GROUNDED_SKIP_SECOND - 0.01}, False),
        ({"tool_agreement": 0.0}, False),
        ({}, False),  # no tool, no grounding
    ],
)
def test_exact_evidence_boundaries(signals, skips):
    assert (ConfidenceChecker._exact_evidence(signals) is not None) is skips


async def test_easy_skip_wins_over_exact_evidence(config):
    """Easy + sure: the estimator prior is added, not the D84 evidence reason."""
    small = config.tiers["small"]
    reg = fake_registry(config, default=None)
    easy = EASY_CALC.model_copy(update={"difficulty": "easy"})
    conf, calls = await _check(
        config, reg, "It is 397.8.", [_calc_step(397.8), _gen_step(small)], easy
    )
    assert calls == [] and conf.signals["prior"] == 0.9
    assert "easy" in conf.details["second_opinion"]


async def test_verify_failed_never_passes_in_a_verify_every_answer_app(config):
    """Live 7 Dec: verify hit 429, grounding alone gave 1.00 and the kids' answer passed."""
    reg = fake_registry(config, {config.tiers["medium"]: ["4"]})
    broken = StepResult(node_id="verify", type="verify", output=None, error="429")
    conf, _ = await _check(config, reg, "4", [_gen_step(config.tiers["small"]), broken], KIDS_EASY)
    assert not conf.passed and conf.failed_signal == "verify_failed"
    assert conf.details["verify_error"] == "429"


def test_fullwidth_citation_brackets_count():
    from neuroroute.pipeline.confidence import cited_numbers

    assert cited_numbers("first【1】 and [2, 3]") == {1, 2, 3}
