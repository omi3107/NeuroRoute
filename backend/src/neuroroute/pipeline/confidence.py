"""[5] Confidence check: question + answer + steps + profile + app -> Confidence.

Combines independent signals into one **reliability score** 0-1 (not a
probability until SPEC-06's calibration plot validates it):

- `agreement` (main, D8): a cheap model from the *other* family answers too.
  Same key words -> agree; very short and different ("Paris" vs "Lyon") ->
  disagree; anything else (paraphrases, long answers): a small model is asked
  "same meaning? YES/NO". Skipped for easy, low-risk, clear requests.
- `verifier`: the `verify` node's grade (risky requests only).
- `logprobs`: mean token probability, when the provider returns it.
- `tool_agreement` (T-02.01): the calculator's exact result is a number in the
  answer (1.0) or not (0.0). Weighs as much as the prior: exact maths beats opinion.
- `citations` (T-02.02, T-03.02): every [n] in the answer is a real source (doc or web, 1.0) or
  one is made up (0.0). Only when there were sources and the answer cites.
- `grounding` (T-03.04): fraction of answer sentences a small model finds in the
  doc sources. Only when the answer had doc sources. Weighs like citations: a claim
  not in the docs fails the check alone, and the controller retrieves again.
- `prior`: when the second opinion is skipped, the estimator's own confidence.

The worst signal below its pass mark is reported as `failed_signal`, so the
controller (T-01.06) can pick a targeted fix.
"""

import re

from neuroroute.config import AppConfig, AppProfile
from neuroroute.pipeline.calibration import apply as apply_calibration
from neuroroute.pipeline.grounding import GroundingChecker
from neuroroute.pipeline.models import ModelCall, ask, other_family, prob_from_logprob
from neuroroute.pipeline.sources import EVIDENCE_STEPS, numbered_sources, should_abstain
from neuroroute.pipeline.types import Confidence, StepResult, TaskProfile
from neuroroute.providers.base import Message, ProviderError
from neuroroute.providers.registry import ProviderRegistry

# How much each signal counts in the weighted average (hand-set; tuned in SPEC-06).
WEIGHTS = {
    "agreement": 0.5,
    "verifier": 0.3,
    "tool_agreement": 1.0,  # exact result: a wrong number must fail the check alone
    "citations": 1.0,  # a made-up source number is a made-up fact: fails alone
    "grounding": 1.0,  # claim not in the docs = made-up fact: fails alone (D41)
    "logprobs": 0.1,
    "prior": 1.0,  # only present when no second opinion ran
    "abstained": 1.0,  # CRAG said "not in my knowledge" (D42): a fixed, honest reply
    "answered": 1.0,  # the reply dodges the question (D64): fails alone
}
SIGNAL_PASS = 0.5  # a signal below this counts as "failed"
# What the controller is told when a signal fails (its rule table keys, T-01.06).
FAILED_NAME = {
    "agreement": "disagreement",  # the two models disagree -> bigger tier
    "verifier": "verifier_low",  # grader unhappy / missing evidence -> web search
    "tool_agreement": "tool_disagreement",  # tool result differs -> rerun tool
    "citations": "bad_citation",  # cites [n] with no source n -> default ladder
    "grounding": "grounding_failed",  # claim not in the docs -> redo retrieval
    "logprobs": "low_logprobs",
    "prior": "unsure",
    "abstained": "abstained",
    "answered": "non_answer",  # dodged the question -> bigger model (D64)
}
SHORT_ANSWER_WORDS = 12  # both this short and same key words -> agree, no LLM
ATOMIC_ANSWER_WORDS = 3  # both this short and different words -> disagree, no LLM
NO_SIGNAL_SCORE = 0.5

# D84: only the final answer is compared, so ask for that alone (no working):
# shorter replies cost less and usually settle by word compare, not an LLM.
SECOND_OPINION_PROMPT = (
    "Answer the question. Reply with only the final answer in one or two short "
    "sentences, no working or explanation."
)
SECOND_OPINION_MAX_TOKENS = 200
# D84: a grounding score at or above this means the docs back the answer; a 2nd
# model without the docs can't judge it better, so it is not asked.
GROUNDED_SKIP_SECOND = 0.8
# Bump when the check's rules change, so eval caches don't reuse old answers.
CHECK_VERSION = "d84"  # D88: back to the D84 rules (test3)
SAME_MEANING_PROMPT = (
    "You compare two answers to the same question. Reply with only YES if they give "
    "the same answer (same facts and conclusion, wording may differ), otherwise only NO."
)
# D64: replies that dodge instead of answering. Only the opening is checked: a full
# answer may end with "tell me your model and I can say more".
NON_ANSWER_OPENING_CHARS = 200
_NON_ANSWER = re.compile(
    r"\bi (?:do not|don't|dont) have (?:access|any|enough|specific|the specific|information|"
    r"details|data)"
    r"|\bi need to know (?:which|what|more)"
    r"|\b(?:which|what) (?:specific |exact )?(?:\w+ ){0,3}(?:are|were) you referring to"
    r"|\byou (?:didn't|did not|haven't|have not) (?:specify|specified|mention|say)"
    r"|\bcould you (?:please )?(?:clarify|specify|tell me which|tell me what|provide)"
    r"|\bi(?:'m| am) not (?:able to find|sure) which"
    r"|\bplease (?:specify|clarify) (?:which|what)",
    re.IGNORECASE,
)


def is_non_answer(answer: str) -> bool:
    """True if the reply opens by dodging (asks which product, says it lacks info)."""
    return bool(_NON_ANSWER.search(answer[:NON_ANSWER_OPENING_CHARS]))


_STOPWORDS = {"a", "an", "the", "is", "are", "was", "were", "it", "its", "of", "answer", "that"}


def threshold(config: AppConfig, profile: TaskProfile, app: AppProfile) -> float:
    """Pass mark: the stricter of the risk-level threshold and the app's quality bar."""
    return max(getattr(config.thresholds, profile.risk), app.quality_bar)


def combine(signals: dict[str, float], pass_mark: float) -> Confidence:
    """Weighted average of the signals present -> score, failed signal, passed."""
    if not signals:
        return Confidence(
            score=NO_SIGNAL_SCORE,
            failed_signal="no_signal",
            threshold=pass_mark,
            passed=pass_mark <= NO_SIGNAL_SCORE,
        )
    total = sum(WEIGHTS[k] for k in signals)
    score = round(sum(WEIGHTS[k] * v for k, v in signals.items()) / total, 3)
    failing = [k for k, v in signals.items() if v < SIGNAL_PASS]
    worst = min(failing, key=lambda k: (signals[k], -WEIGHTS[k])) if failing else None
    failed = FAILED_NAME[worst] if worst else None
    return Confidence(
        score=score,
        signals=signals,
        failed_signal=failed,
        threshold=pass_mark,
        passed=score >= pass_mark,
    )


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if w not in _STOPWORDS}


def short_answers_agree(a: str, b: str) -> bool:
    """Same key words: one answer's words are all inside the other's ("4" vs "It is 4.")."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return wa <= wb or wb <= wa


# 1,180,591 / 2,34,000 / 397.8 / -2 / −2 / 1.18e21 (not the 2 in "v2")
_NUMBER = re.compile(
    r"(?<!\w)(?P<sign>[-−])?"
    r"(?P<int>\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)"
    r"(?:\.(?P<dec>\d+))?(?:[eE](?P<exp>[-+]?\d+))?"
)


def tool_agrees(answer: str, value: float) -> bool:
    """Some number in the answer equals the tool's value. Rounded decimals count
    ("0.33" for 1/3, "1.18e21" for 2^70: rounded to the digits shown); a whole
    number only counts if it is the exact value ("398" is not 397.8)."""
    for m in _NUMBER.finditer(answer):
        decimals = len(m["dec"] or "")
        exponent = int(m["exp"] or 0)
        n = float(f"{m['int'].replace(',', '')}.{m['dec'] or 0}e{exponent}")
        if m["sign"]:
            n = -n
        rounded = decimals > 0 or exponent != 0
        tol = 0.5 * 10.0 ** (exponent - decimals) if rounded else 0.0
        if abs(n - value) <= max(tol, 1e-9 * abs(value)):
            return True
    return False


def _tool_value(steps: list[StepResult], plan_index: int) -> float | None:
    """The calculator's value from this plan's tool step, if it ran without error."""
    for s in reversed(steps):
        out = s.output
        if s.type == "tool" and s.plan_index == plan_index and isinstance(out, dict):
            result = out.get("result")
            if out.get("tool") == "calculator" and s.error is None and result:
                return float(result["value"])
    return None


# [1], [1][2], [1, 3]
# [1] and the 【1】 brackets gpt-oss uses (live 7 Dec)
_CITATION = re.compile(r"[\[【](\d{1,3}(?:\s*,\s*\d{1,3})*)[\]】]")


def cited_numbers(answer: str) -> set[int]:
    """Source numbers the answer cites."""
    return {int(n) for m in _CITATION.finditer(answer) for n in m[1].split(",")}


def _plan_sources(steps: list[StepResult], plan_index: int) -> list[dict]:
    """Sources (doc sections + web results) this plan's answer was given."""
    return numbered_sources(
        s.output for s in steps if s.plan_index == plan_index and s.type in EVIDENCE_STEPS
    )


def _abstained(steps: list[StepResult], plan_index: int) -> bool:
    return should_abstain(s.output for s in steps if s.plan_index == plan_index)


def _words_len(text: str) -> int:
    return len(text.split())


class ConfidenceChecker:
    def __init__(self, config: AppConfig, registry: ProviderRegistry):
        self._config = config
        self._registry = registry
        self._grounding = GroundingChecker(config, registry)

    def skips_second_opinion(self, profile: TaskProfile, verified: bool = False) -> bool:
        """Easy, low-risk requests the estimator is sure about don't pay for a 2nd model.
        If the app wants every answer verified (kids' app), the verifier's grade must
        exist: it then replaces the 2nd opinion (D70)."""
        return (
            profile.difficulty == "easy"
            and profile.risk == "low"
            and (verified or not profile.needs_verification)
            and profile.estimator_confidence >= self._config.estimator.unsure_below
        )

    async def check(
        self,
        question: str,
        answer: str,
        steps: list[StepResult],
        profile: TaskProfile,
        app: AppProfile,
    ) -> tuple[Confidence, list[ModelCall]]:
        """Returns the confidence and the model calls it made (for tokens / cost)."""
        calls: list[ModelCall] = []
        signals: dict[str, float] = {}
        details: dict = {}
        gen_i = next(
            (i for i in range(len(steps) - 1, -1, -1)
             if steps[i].type == "generate" and steps[i].error is None),
            None,
        )  # fmt: skip
        gen = steps[gen_i] if gen_i is not None else None
        if gen is not None and _abstained(steps, gen.plan_index):
            # "not in my knowledge" after the corrective check: nothing to compare
            # or ground, and escalating would only search the same docs again.
            conf = combine({"abstained": 1.0}, threshold(self._config, profile, app))
            details = {"abstained": "corrective check: docs don't cover it, no web search"}
            return conf.model_copy(update={"details": details}), calls

        # -- verifier grade, only if it graded this answer (came after it)
        after = steps[gen_i + 1 :] if gen_i is not None else []
        verify = next((s for s in reversed(after) if s.type == "verify"), None)
        grade = verify.output.get("score") if verify and isinstance(verify.output, dict) else None
        if grade is not None and verify.error is None:
            signals["verifier"] = float(grade)
        # The app wants every answer verified, but the verify call failed (live
        # 7 Dec: 429): the answer must not pass on the other signals alone.
        verify_missing = (
            profile.needs_verification and verify is not None and "verifier" not in signals
        )
        if verify_missing:
            details["verify_error"] = verify.error or "verifier gave no grade"

        # -- tool agreement: the calculator's exact value appears in the answer
        if gen is not None and (value := _tool_value(steps, gen.plan_index)) is not None:
            signals["tool_agreement"] = 1.0 if tool_agrees(answer, value) else 0.0
            details["tool_value"] = value

        # -- citations: every [n] must be one of the sources given (no signal
        #    if there were no sources or the answer cites nothing)
        sources = _plan_sources(steps, gen.plan_index) if gen is not None else []
        count = len(sources)
        if count and (cited := cited_numbers(answer)):
            bad = sorted(n for n in cited if not 1 <= n <= count)
            signals["citations"] = 0.0 if bad else 1.0
            if bad:
                details["bad_citations"] = bad

        # -- grounding: are the answer's sentences in the doc sources?
        # Only when the answer had doc sources (D41); checked against *all* its
        # sources, so a sentence backed by a web result isn't marked unsupported.
        if any(s["kind"] == "doc" for s in sources):
            try:
                g = await self._grounding.check(answer, sources)
                calls += g.calls
                details.update(g.details)
                if g.score is not None:
                    signals["grounding"] = g.score
            except ProviderError as e:
                details["grounding_error"] = str(e)

        # -- dodged the question? (not for chat: greetings may ask what you need)
        if profile.task != "chat" and is_non_answer(answer):
            signals["answered"] = 0.0
            details["non_answer"] = (
                "reply asks for details / says it lacks info instead of answering"
            )

        # -- logprobs from the answering model
        if gen is not None and gen.logprob_avg is not None:
            signals["logprobs"] = round(prob_from_logprob(gen.logprob_avg), 3)

        # -- second opinion from the other family
        exact = self._exact_evidence(signals)
        if self.skips_second_opinion(profile, verified="verifier" in signals):
            why = "skipped: easy, low-risk, estimator sure"
            if profile.needs_verification:
                # the verifier's grade stands alone: a prior would hide a low grade
                why += "; verifier graded it (D70)"
            else:
                signals["prior"] = profile.estimator_confidence
            details["second_opinion"] = why
        elif exact is not None:  # D84: exact evidence beats a second opinion
            details["second_opinion"] = exact
        elif gen is None or gen.model_id is None:
            details["second_opinion"] = "skipped: no answering model recorded"
        else:
            try:
                agreement = await self._agreement(question, answer, gen.model_id, calls, details)
                if agreement is not None:
                    signals["agreement"] = agreement
            except (ProviderError, ValueError) as e:  # ValueError: no other family in config
                details["second_opinion_error"] = str(e)

        conf = combine(signals, threshold(self._config, profile, app))
        if (cal := self._config.calibration) is not None:
            # D64: pass marks compare against observed accuracy, not the raw mix
            details["raw_score"] = conf.score
            details["calibration"] = cal.fitted_on
            score = apply_calibration(cal.points, conf.score)
            conf = conf.model_copy(update={"score": score, "passed": score >= conf.threshold})
        if verify_missing and conf.passed:
            conf = conf.model_copy(update={"passed": False, "failed_signal": "verify_failed"})
        return conf.model_copy(update={"details": details}), calls

    @staticmethod
    def _exact_evidence(signals: dict[str, float]) -> str | None:
        """Why a 2nd opinion adds nothing (D84): the calculator's value is in the
        answer, or the docs support (almost) every claim. Only passing evidence
        skips it; a failed tool or grounding check still asks the 2nd model."""
        if signals.get("tool_agreement") == 1.0:
            return "skipped: calculator agrees (D84)"
        if signals.get("grounding", 0.0) >= GROUNDED_SKIP_SECOND:
            return "skipped: docs support every claim (D84)"
        return None

    async def _agreement(
        self, question: str, answer: str, gen_model: str, calls: list[ModelCall], details: dict
    ) -> float | None:
        second = other_family(self._config, gen_model, prefer="cheapest")
        call = await ask(
            self._config,
            self._registry,
            second.id,
            [Message("system", SECOND_OPINION_PROMPT), Message("user", question)],
            max_tokens=SECOND_OPINION_MAX_TOKENS,
        )
        calls.append(call)
        details["second_opinion_model"] = call.model_id
        details["second_opinion_answer"] = call.text[:500]

        # Cheap word compare first; the LLM only for what words can't settle
        # (paraphrased sentences, long answers).
        short = (
            _words_len(answer) <= SHORT_ANSWER_WORDS and _words_len(call.text) <= SHORT_ANSWER_WORDS
        )
        if short and short_answers_agree(answer, call.text):
            details["compare"] = "words"
            return 1.0
        atomic = max(_words_len(answer), _words_len(call.text)) <= ATOMIC_ANSWER_WORDS
        if atomic:  # "Paris" vs "Lyon", "4" vs "5"
            details["compare"] = "words"
            return 0.0

        details["compare"] = "llm_same_meaning"
        judge = await ask(
            self._config,
            self._registry,
            self._config.helper,
            [
                Message("system", SAME_MEANING_PROMPT),
                Message(
                    "user",
                    f"Question: {question}\n\nAnswer A: {answer}\n\nAnswer B: {call.text}",
                ),
            ],
            max_tokens=5,
            temperature=0.0,
            role="helper",  # helper fallbacks (D67)
        )
        calls.append(judge)
        verdict = judge.text.strip().upper()
        if verdict.startswith("YES"):
            return 1.0
        if verdict.startswith("NO"):
            return 0.0
        details["compare_error"] = f"unclear same-meaning reply: {judge.text[:50]!r}"
        return None
