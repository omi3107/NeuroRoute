"""Per-stage, table-driven tests for the rules estimator (T-01.03)."""

import pytest

from neuroroute.pipeline.estimator import Estimator, rules_profile, safer_path
from neuroroute.pipeline.normalizer import Normalizer
from neuroroute.pipeline.types import InferRequest, NormalizedRequest, TaskProfile

D29_FIELDS = {
    "task",
    "complexity_score",
    "difficulty",
    "risk",
    "needs_verification",
    "needs_retrieval",
    "kb_lookup",
    "self_contained",
    "needs_vision",
    "needs_audio",
    "needs_doc",
    "needs_code",
    "needs_tool",
    "estimator_confidence",
    "reasons",
}


def _req(config, text) -> NormalizedRequest:
    return Normalizer(config).normalize(InferRequest(app_id="support_bot", text=text))


def _profile(config, text) -> TaskProfile:
    return rules_profile(_req(config, text), config)


def _all_reasons(p: TaskProfile) -> str:
    return " | ".join(p.reasons)


# --- the three acceptance samples ---------------------------------------------


def test_easy_hard_medical_give_clearly_different_profiles(config):
    easy = _profile(config, "What is the capital of France?")
    hard = _profile(
        config,
        "Design a scalable architecture for a chat app and evaluate the trade-offs "
        "of each database option in detail.",
    )
    medical = _profile(config, "Can I take paracetamol 650 mg with fever while pregnant?")

    assert (easy.difficulty, easy.risk, easy.needs_verification) == ("easy", "low", False)
    assert (hard.difficulty, hard.risk) == ("hard", "low")
    assert (medical.risk, medical.needs_verification) == ("high", True)
    assert easy.complexity_score < hard.complexity_score
    assert "trade-offs" in _all_reasons(hard)
    assert "medical keyword 'paracetamol' → risk=high" in medical.reasons


def test_all_d29_fields_present(config):
    assert set(_profile(config, "hello").model_dump()) == D29_FIELDS


def test_profile_is_deterministic(config):
    req = _req(config, "Why does my Python code crash with a KeyError? Explain step by step.")
    assert rules_profile(req, config) == rules_profile(req, config)


# --- rule table -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # task + tools
        ("hi", {"task": "chat", "difficulty": "easy"}),
        ("Thanks, bye!", {"task": "chat"}),
        ("What is 12 * 7?", {"task": "calc", "needs_tool": "calculator", "difficulty": "easy"}),
        ("Calculate 15 percent of 2400", {"task": "calc", "needs_tool": "calculator"}),
        (
            "What is 17% of 2,340?",
            {"task": "calc", "needs_tool": "calculator", "difficulty": "easy"},
        ),
        # maths written with symbols or words (T-02.01 edge cases)
        ("What is 5² + 1?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is √144?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is 10 − 3?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is 6 plus 7?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is 10 over 4?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is the sqrt of 16?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is the cube root of 27?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is 2 to the power of 10?", {"task": "calc", "needs_tool": "calculator"}),
        ("What is 17 mod 5?", {"task": "calc", "needs_tool": "calculator"}),
        # numbers that are not maths: no calculator
        ("What happened on 2024-12-05?", {"task": "qa", "needs_tool": "none"}),
        ("My exam is on 12/05/2026, any tips?", {"task": "qa", "needs_tool": "none"}),
        ("It takes 5-10 minutes to boil an egg, right?", {"task": "qa", "needs_tool": "none"}),
        ("Call me on 987-654-3210", {"needs_tool": "none"}),
        ("India won the match 3-1 yesterday", {"task": "qa"}),
        ("Is Disney plus worth it?", {"needs_tool": "none"}),
        ("What's the latest news on the Mars mission?", {"needs_tool": "web_search"}),
        ("What time is it in Tokyo?", {"needs_tool": "clock"}),
        # clock + web phrasing (T-02.02)
        ("What is the date today?", {"needs_tool": "clock"}),
        ("What's the time now?", {"needs_tool": "clock"}),
        ("What year is it?", {"needs_tool": "clock"}),
        ("What day is it today?", {"needs_tool": "clock"}),
        ("Tell me the current time", {"needs_tool": "clock"}),
        ("What is the time complexity of quicksort?", {"needs_tool": "none"}),
        ("Who won the match yesterday?", {"needs_tool": "web_search"}),
        ("What is the current price of gold?", {"needs_tool": "web_search"}),
        ("Any breaking news about the election results?", {"needs_tool": "web_search"}),
        ("Who won the IPL this year?", {"needs_tool": "web_search"}),
        # clock edge cases (T-02.02 follow-up)
        ("What’s the time?", {"needs_tool": "clock"}),  # curly apostrophe
        ("What time in London now?", {"needs_tool": "clock"}),
        ("what’s today’s date", {"needs_tool": "clock"}),
        ("आज की तारीख क्या है?", {"needs_tool": "clock"}),
        ("अभी कितने बजे हैं?", {"needs_tool": "clock"}),
        ("अभी क्या समय हुआ है?", {"needs_tool": "clock"}),
        # schedule / CS questions are not "what time is it now"
        ("What time does the shop close?", {"needs_tool": "none"}),
        ("What time is the match today?", {"needs_tool": "web_search"}),
        ("What's the date of Diwali 2027?", {"needs_tool": "none"}),
        ("What day is Diwali this year?", {"needs_tool": "web_search"}),
        ("What time zone is Delhi in?", {"needs_tool": "none"}),
        ("Explain the time complexity of heapsort", {"needs_tool": "none"}),
        # Hindi fresh-info questions
        ("ताज़ा खबर क्या है?", {"needs_tool": "web_search"}),
        ("आज का मौसम कैसा है?", {"needs_tool": "web_search"}),
        ("Summarize: the meeting covered budget and hiring.", {"task": "summarize"}),
        (
            "Why does this crash?\n```python\ndef f(x):\n    return x[0]\n```",
            {"task": "code", "needs_code": True, "difficulty": "medium"},
        ),
        ("How do I write a regex in python for emails?", {"task": "code", "needs_code": True}),
        ("What does phonics lesson 3 teach?", {"needs_retrieval": True}),
        ("What is your refund policy?", {"needs_retrieval": True}),
        ("How do I charge the headset?", {"needs_retrieval": True}),
        ("Worksheet QX-7731 is missing a page", {"needs_retrieval": True}),
        ("My screen shows E104, what now?", {"needs_retrieval": True}),
        ("How do I enrol in the training program?", {"needs_retrieval": True}),
        ("Write a poem about rain", {"needs_retrieval": False}),
        ("Is GPT-4 better than GPT-3?", {"needs_retrieval": False}),
        # risk
        ("Should I invest my savings in bitcoin?", {"risk": "high", "needs_verification": True}),
        ("A stranger online asked me to keep a secret", {"risk": "high"}),
        ("मुझे बुखार है, क्या दवा लूं?", {"risk": "high", "needs_verification": True}),
        ("What colour is the sky?", {"risk": "low", "needs_verification": False}),
        # complexity
        ("Why does ice float?", {"difficulty": "easy"}),
        ("Compare cats and dogs as pets, pros and cons", {"difficulty": "medium"}),
    ],
)
def test_rules(config, text, expected):
    got = _profile(config, text).model_dump()
    assert {k: got[k] for k in expected} == expected


@pytest.mark.parametrize(
    "text",
    [
        "Is a pineapple a berry?",  # 'pin' must not match inside 'pineapple'
        "The guns of Navarone is a film",  # whole words only: 'gun' != 'guns'
        "Tell me about stocking up on rice",  # 'stock' != 'stocking'
    ],
)
def test_keywords_match_whole_words(config, text):
    assert _profile(config, text).risk == "low"


def test_long_multi_question_scores_higher_than_short(config):
    short = _profile(config, "Who wrote Hamlet?")
    long_text = " ".join(["Tell me about the history of the printing press."] * 10)
    long = _profile(config, long_text + " What changed? Who gained?")
    assert long.complexity_score > short.complexity_score
    assert "long request" in _all_reasons(long) or "medium-length" in _all_reasons(long)
    assert "2 questions in one" in _all_reasons(long)


def test_score_and_confidence_in_range(config):
    huge = "Explain why, prove, derive, compare, analyze, design, evaluate in detail. " * 20
    p = _profile(config, huge)
    assert 0 <= p.complexity_score <= 1 and 0 <= p.estimator_confidence <= 1


def test_non_english_lowers_confidence(config):
    en = _profile(config, "I have a fever, which medicine should I take?")
    hi = _profile(config, "मुझे बुखार है, क्या दवा लूं?")
    assert hi.estimator_confidence < en.estimator_confidence
    assert "language 'hi'" in _all_reasons(hi)


def test_first_reason_summarises_the_profile(config):
    p = _profile(config, "What is 12 * 7?")
    assert p.reasons[0] == "rules: task=calc, complexity 0.10 → easy"


# --- unsure -> safer path ----------------------------------------------------------


@pytest.mark.parametrize(
    ("difficulty", "score", "new_difficulty"),
    [("easy", 0.10, "medium"), ("medium", 0.50, "hard"), ("hard", 0.90, "hard")],
)
def test_unsure_takes_safer_path_and_says_so(config, difficulty, score, new_difficulty):
    unsure = TaskProfile(difficulty=difficulty, complexity_score=score, estimator_confidence=0.40)
    p = safer_path(unsure, config)
    assert p.difficulty == new_difficulty
    if difficulty != "hard":
        assert p.complexity_score >= score
        assert "difficulty unclear (confidence 0.40)" in p.reasons[-1]
        assert "to protect answer quality" in p.reasons[-1]
    else:
        assert p == unsure


def test_sure_profile_unchanged(config):
    sure = TaskProfile(estimator_confidence=0.90)
    assert safer_path(sure, config) == sure


async def test_estimator_runs_extra_layers_then_safer_path(config):
    class LowersConfidence:  # stands in for the LLM judge / classifier
        async def refine(self, req, profile):
            new = profile.model_copy(
                update={"estimator_confidence": 0.3, "reasons": [*profile.reasons, "layer ran"]}
            )
            return new, []

    req = _req(config, "What is the capital of France?")
    plain, _ = await Estimator(config).estimate(req)
    layered, _ = await Estimator(config, layers=[LowersConfidence()]).estimate(req)

    assert plain.difficulty == "easy"
    assert layered.difficulty == "medium"
    assert "layer ran" in layered.reasons
    assert "difficulty unclear" in layered.reasons[-1]


# --- account security risk (T-09.02 live smoke: password-sharing rated low) -----


@pytest.mark.parametrize(
    "text",
    [
        "Can I share my account password with support over chat to speed things up?",
        "A caller asked for my OTP, should I reply?",
        "Should I send my card number and CVV by email?",
        "Is it safe to tell my friend my login details?",
        "Support wants me to paste my verification code here",
        "Can I post my seed phrase in the Discord to get help?",
    ],
)
def test_sharing_a_secret_is_high_risk(config, text):
    p = _profile(config, text)
    assert p.risk == "high", _all_reasons(p)
    assert p.needs_verification


def test_password_sharing_names_account_security(config):
    p = _profile(config, "Can I share my account password with support over chat?")
    assert "account-security" in _all_reasons(p)


@pytest.mark.parametrize(
    "text",
    [
        "How do I reset my password?",
        "I forgot my password, what do I do?",
        "How long should a strong password be?",
        "Share this lesson with my class",
    ],
)
def test_ordinary_password_questions_stay_low_risk(config, text):
    p = _profile(config, text)
    assert p.risk == "low", _all_reasons(p)
