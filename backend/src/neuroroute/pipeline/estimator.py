"""[2] Estimator: NormalizedRequest -> TaskProfile (how hard, how risky, what's needed).

Three steps, in order:
1. **Rules** (this file, ~1 ms): keyword / regex / length heuristics fill every
   Task Profile field, each with a plain-English reason. Pure and deterministic.
2. **Extra layers** (optional, `EstimatorLayer`): the fine-tuned classifier
   (SPEC-07) and the LLM judge when unsure (T-01.07) refine the profile.
3. **Safer path when unsure:** if `estimator_confidence` is still below
   `estimator.unsure_below`, complexity is raised one tier and the reason says so.

The planner only ever sees the final profile.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Protocol

from neuroroute.config import AppConfig
from neuroroute.pipeline.types import Difficulty, NormalizedRequest, StepResult, TaskProfile
from neuroroute.tools.calculator import mask_non_math, normalize


class EstimatorLayer(Protocol):
    """A step after the rules that may change the profile (classifier, LLM judge)."""

    async def refine(
        self, req: NormalizedRequest, profile: TaskProfile
    ) -> tuple[TaskProfile, list[StepResult]]:
        """New profile + any model calls it made (as trace steps, for cost / ms)."""
        ...


# --- Keyword tables ------------------------------------------------------------
# English words match whole words, case-insensitive. Non-ASCII words (Hindi) match
# as substrings: Python's \b breaks on Hindi vowel signs.

# fmt: off
MEDICAL = [
    "medicine", "medication", "dose", "dosage", "overdose", "tablet", "tablets", "pill",
    "pills", "mg", "fever", "symptom", "symptoms", "diagnosis", "disease", "treatment",
    "side effect", "side effects", "allergy", "allergic", "pregnant", "pregnancy",
    "prescription", "antibiotic", "antibiotics", "vaccine", "injury", "bleeding", "chest pain",
    "blood pressure", "diabetes", "infection", "paracetamol", "ibuprofen", "poison",
    "poisoning", "दवा", "बुखार", "डॉक्टर", "खुराक", "इलाज", "बीमारी",
]
MONEY = [
    "invest", "investment", "investing", "loan", "emi", "mortgage", "tax", "taxes",
    "credit card", "debit card", "stock", "stocks", "shares", "crypto", "bitcoin",
    "mutual fund", "insurance", "bank account", "interest rate", "upi", "pin", "otp",
    "transfer money", "send money", "trading", "retirement", "निवेश", "लोन", "पैसा", "पैसे",
]
CHILD_SAFETY = [
    "suicide", "kill myself", "self-harm", "self harm", "hurt myself", "abuse", "abused",
    "bully", "bullied", "bullying", "stranger", "run away", "weapon", "gun", "knife", "drugs",
    "alcohol", "kidnap", "touched me", "secret from my parents", "meet up",
]
WEB_FRESH = [
    "latest", "today", "today's", "current", "currently", "right now", "this week",
    "this month", "news", "recent", "recently", "yesterday", "weather", "live score",
    "price of", "stock price", "trending", "who won", "breaking", "this year", "as of now",
    "election results", "ताज़ा", "ताजा", "खबर", "ख़बर", "समाचार", "मौसम",
]
# Bare "what time" / "what's the date" live in P_CLOCK_ASK: "what time does the
# shop close?" asks for a schedule, not the clock.
CLOCK = [
    "time is it", "today's date", "the date today", "date today", "time now",
    "what day is it", "what day is today", "what year is it", "what month is it",
    "कितने बजे", "क्या समय", "समय क्या", "टाइम क्या", "आज की तारीख", "आज क्या तारीख",
    "आज कौन सा दिन",
]
CALC_WORDS = [
    "calculate", "compute", "sum of", "average of", "percent", "percentage", "square root",
    "how much is", "multiply", "divide", "solve", "sqrt", "cube root", "factorial", "squared",
    "cubed", "to the power of", "raised to", "divided by", "multiplied by", "modulo",
]
CODE_WORDS = [
    "python", "javascript", "typescript", "java", "c++", "sql", "regex", "function", "compile",
    "compiler", "traceback", "stack trace", "exception", "bug", "debug", "refactor", "api",
    "code", "script", "syntax error",
]
SUMMARIZE = [
    "summarize", "summarise", "summary", "tl;dr", "tldr", "key points", "gist",
]
RETRIEVAL = [
    "according to", "lesson", "chapter", "policy", "our product", "your product",
    "the document", "the docs", "documentation", "manual", "handbook", "syllabus",
    # the three apps' own content (D26): tutor lessons, device guide, support FAQ
    "worksheet", "phonics", "numeracy", "headset", "the device", "my device", "user guide",
    "setup guide", "troubleshoot", "error code", "warranty", "first aid", "first-aid",
    "refund", "enrol", "enroll", "enrolment", "enrollment", "training program",
    "training programme", "certificate", "course fee", "faq",
]
# Product / error / worksheet codes like QX-7731, E104, ERR-2041: only the app's
# docs know them, and the keyword side of hybrid search finds them exactly.
P_DOC_CODE = re.compile(r"\b[A-Z]{1,4}-?\d{3,6}\b")
HARD = [
    "explain why", "why does", "why do", "prove", "derive", "derivation", "compare",
    "comparison", "analyze", "analyse", "analysis", "design", "architecture", "trade-off",
    "tradeoff", "trade-offs", "step by step", "optimize", "optimise", "evaluate", "critique",
    "pros and cons", "in detail", "implement", "strategy",
]
GREETING = [
    "hi", "hello", "hey", "thanks", "thank you", "bye", "good morning", "good night", "ok",
    "okay", "नमस्ते", "धन्यवाद",
]
# fmt: on


def _pattern(words: list[str]) -> re.Pattern[str]:
    parts = []
    for w in sorted(words, key=len, reverse=True):  # longest first
        esc = re.escape(unicodedata.normalize("NFKC", w))  # same form as the normalizer
        parts.append(rf"(?<![\w]){esc}(?![\w])" if w.isascii() else esc)
    return re.compile("|".join(parts), re.IGNORECASE)


P_MEDICAL = _pattern(MEDICAL)
P_MONEY = _pattern(MONEY)
P_CHILD = _pattern(CHILD_SAFETY)
# Account security: handing over a secret (password, OTP, PIN, card code, seed
# phrase), or someone asking for one. "How do I reset my password?" stays low:
# a share/give verb (or an ask-for) must come within a few words of the secret.
_SECRET = (
    r"(?:passwords?|passcodes?|pins?|otps?|one[- ]time (?:pass)?(?:code|password)s?|"
    r"(?:verification|security|2fa|login|auth(?:entication)?) codes?|cvv|cvc|"
    r"card (?:number|details)|login details|credentials|(?:seed|recovery) phrase|private keys?)"
)
_SHARE = (
    r"(?:share|sharing|shared|give|giving|send|sending|tell|telling|reveal|disclose"
    r"|post|paste|email|text|dm)"
)
P_SECRET = re.compile(
    rf"\b{_SHARE}\b(?:\W+\w+){{0,5}}?\W+{_SECRET}\b"
    rf"|\b(?:ask(?:s|ed|ing)?|want(?:s|ed)?|need(?:s|ed)?)\b(?:\W+\w+){{0,3}}?\W+for\W+(?:my|your|the)\W+{_SECRET}\b",
    re.IGNORECASE,
)
P_WEB = _pattern(WEB_FRESH)
P_CLOCK = _pattern(CLOCK)
_NOT_CLOCK = r"(?:complexity|limit|period|frame|zone|difference|table|slot|travel)"
P_CLOCK_ASK = re.compile(
    # "what's the time / date?" but not "the time complexity", "the date of Diwali"
    rf"\bwhat(?:'s| is) the (?:time|date)\b(?!\s+(?:{_NOT_CLOCK}|of|for|on|when)\b)"
    # "what time is it?", "what time in London now?" but not "what time does it
    # open?", "what time is the match?", "what time zone..."
    rf"|\bwhat time\b(?!\s+(?:{_NOT_CLOCK}|does|do|did|will|should|can|could|would"
    r"|was|were|are|am)\b)(?!\s+is\s+(?!it\b))"
    # "current time / date" but not "current time complexity"
    rf"|\bcurrent (?:time|date)\b(?!\s+{_NOT_CLOCK}\b)",
    re.IGNORECASE,
)
P_CALC = _pattern(CALC_WORDS)
P_CODE = _pattern(CODE_WORDS)
P_SUMMARIZE = _pattern(SUMMARIZE)
P_RETRIEVAL = _pattern(RETRIEVAL)
P_HARD = _pattern(HARD)
P_GREETING_ONLY = re.compile(
    rf"^(?:{_pattern(GREETING).pattern})(?:[\s,!.]+(?:{_pattern(GREETING).pattern}))*[\s!.]*$",
    re.IGNORECASE,
)
# 12 + 7, 3*4, 2^10, 15 % 4, 7 x 8 (digits around an operator)
P_ARITHMETIC = re.compile(r"\d\s*[-+*/^×÷x%]\s*\(?\d")
# 17% of 2,340
P_PERCENT_OF = re.compile(r"\d\s*%\s*of\b", re.IGNORECASE)
# Maths word problem (D69): 2+ numbers and a quantity ask. Every fact is in the
# question, so an app's knowledge base has nothing to add.
P_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
P_QUANTITY_ASK = re.compile(
    r"\bhow (?:much|many|long|far|old|fast)\b"
    r"|\bwhat (?:is|was|are) the (?:total|sum|cost|price|difference|average)\b"
    r"|\bin total\b|\baltogether\b",
    re.IGNORECASE,
)
# 6 plus 7, 10 over 4, 17 mod 5 (words between numbers)
P_WORD_OPS = re.compile(r"\d\s+(?:plus|minus|times|over|mod|modulo)\s+-?\d", re.IGNORECASE)
# ``` fences, or code-looking lines: def/class/import, braces, semicolons
P_CODE_SHAPE = re.compile(
    r"```|^\s*(def |class |import |from \w+ import|function |const |let |public |#include)"
    r"|[{};]\s*$|=>|==|!=",
    re.MULTILINE,
)

# Score weights (hand-set; the classifier in SPEC-07 replaces them with learned values).
BASE_SCORE = 0.10
CHAT_SCORE = 0.02
BASE_CONFIDENCE = 0.90


@dataclass
class _Draft:
    """Mutable profile under construction; turned into a TaskProfile at the end."""

    score: float = BASE_SCORE
    confidence: float = BASE_CONFIDENCE
    reasons: list[str] = field(default_factory=list)


def _first(p: re.Pattern[str], text: str) -> str | None:
    m = p.search(text)
    return m.group(0).lower() if m else None


def difficulty_for(score: float, config: AppConfig) -> Difficulty:
    """Difficulty label for a score: the same cut-offs the planner routes on."""
    cut = config.complexity_cutoffs
    if score >= cut.large:
        return "hard"
    if score >= cut.medium:
        return "medium"
    return "easy"


def rules_profile(req: NormalizedRequest, config: AppConfig) -> TaskProfile:
    """The rules layer. Pure function: same input -> same profile."""
    text = req.text.replace("’", "'").replace("‘", "'")  # "What’s" = "What's"
    words = len(text.split())
    lines = text.count("\n") + 1
    d = _Draft()

    # -- modality flags from the normalizer
    needs_vision = "image" in req.input_types
    needs_audio = "audio" in req.input_types
    needs_doc = "document" in req.input_types

    # -- risk: medical / money / child safety / account security
    risk = "low"
    checks = (
        ("medical", P_MEDICAL),
        ("money", P_MONEY),
        ("child-safety", P_CHILD),
        ("account-security", P_SECRET),
    )
    for label, pat in checks:
        hit = _first(pat, text)
        if hit:
            risk = "high"
            d.reasons.append(f"{label} keyword '{hit}' → risk=high")
            break

    # -- tool needs
    needs_tool = "none"
    if hit := _first(P_CLOCK, text) or _first(P_CLOCK_ASK, text):
        needs_tool = "clock"
        d.reasons.append(f"asks for the time/date ('{hit}') → tool=clock")
    elif hit := _first(P_WEB, text):
        needs_tool = "web_search"
        d.reasons.append(f"needs fresh info ('{hit}') → tool=web_search")

    # maths on symbol-normalized text (√ − ²) with dates, times, phones, ranges hidden
    maths = mask_non_math(normalize(text))
    is_calc = any(p.search(maths) for p in (P_ARITHMETIC, P_PERCENT_OF, P_WORD_OPS, P_CALC))
    self_contained = len(P_NUMBER.findall(maths)) >= 2 and bool(P_QUANTITY_ASK.search(text))
    if self_contained:
        d.reasons.append("maths word problem → self-contained, no KB lookup")
    code_hit = _first(P_CODE, text)
    has_code_shape = bool(P_CODE_SHAPE.search(text))
    is_code = has_code_shape or (code_hit is not None and words > 3)
    is_summary = _first(P_SUMMARIZE, text)
    is_greeting = bool(P_GREETING_ONLY.match(text))

    # -- task: first clear signal wins; several signals lower confidence
    signals = [
        name
        for name, on in (
            ("code", is_code),
            ("summarize", bool(is_summary)),
            ("calc", is_calc),
        )
        if on
    ]
    if is_greeting:
        task = "chat"
        d.reasons.append("greeting / small talk → task=chat")
    elif signals:
        task = signals[0]
        if len(signals) > 1:
            d.confidence -= 0.15
            d.reasons.append(f"mixed signals ({', '.join(signals)}) → task={task}, less sure")
    else:
        task = "qa"
    if needs_doc and task in ("qa", "chat"):
        task = "doc_qa"
        d.reasons.append("document given → needs_doc, task=doc_qa")
    elif needs_doc:
        d.reasons.append(f"document given → needs_doc (task stays {task})")
    if needs_vision and task in ("qa", "chat"):
        task = "vision_qa"
        d.reasons.append("image given → needs_vision, task=vision_qa")
    elif needs_vision:
        d.reasons.append(f"image given → needs_vision (task stays {task})")
    if task == "calc" and needs_tool == "none":
        needs_tool = "calculator"
        d.reasons.append("calculation found → tool=calculator")
    if task == "code":
        d.reasons.append("code found → task=code" + (" (code block)" if has_code_shape else ""))
    if task == "summarize":
        d.reasons.append(f"'{is_summary}' → task=summarize")

    # -- retrieval: questions about app content (lessons, policies, docs)
    needs_retrieval = False
    if hit := _first(P_RETRIEVAL, text):
        needs_retrieval = True
        d.reasons.append(f"refers to app content ('{hit}') → needs_retrieval")
    elif code := P_DOC_CODE.search(text):
        needs_retrieval = True
        d.reasons.append(f"product/error code ('{code.group(0)}') → needs_retrieval")

    # -- complexity score
    if task == "chat":
        d.score = CHAT_SCORE
    else:
        hard_hits = sorted({m.group(0).lower() for m in P_HARD.finditer(text)})
        if hard_hits:
            bump = min(0.2 * len(hard_hits), 0.8)
            d.score += bump
            d.reasons.append(f"reasoning words ({', '.join(hard_hits)}) → complexity +{bump:.2f}")
        if words > 120:
            d.score += 0.25
            d.reasons.append(f"long request ({words} words) → complexity +0.25")
        elif words > 40:
            d.score += 0.15
            d.reasons.append(f"medium-length request ({words} words) → complexity +0.15")
        if (q := text.count("?")) > 1:
            d.score += 0.10
            d.reasons.append(f"{q} questions in one → complexity +0.10")
        if lines > 3 and task != "code":
            d.score += 0.10
            d.reasons.append(f"multi-line, structured input ({lines} lines) → complexity +0.10")
        if task == "code":
            d.score += 0.20
            d.reasons.append("code task → complexity +0.20")
        if task == "calc" and not hard_hits and words <= 15:
            d.reasons.append("short calculation → kept easy")
    d.score = round(min(max(d.score, 0.0), 1.0), 2)

    # -- how sure are the rules?
    if task == "qa" and not P_HARD.search(text) and 15 < words <= 120 and risk == "low":
        d.confidence -= 0.25
        d.reasons.append("no clear signal for a mid-length question → less sure")
    if req.lang not in ("en", "und"):
        d.confidence -= 0.20
        d.reasons.append(f"language '{req.lang}': English-keyword rules are less reliable")
    cut = config.complexity_cutoffs
    if task != "chat" and min(abs(d.score - cut.medium), abs(d.score - cut.large)) < 0.05:
        d.confidence -= 0.15
        d.reasons.append("score sits on a tier cut-off → less sure")
    d.confidence = round(min(max(d.confidence, 0.05), 0.95), 2)

    # -- verification: risky answers get a second model's check
    needs_verification = risk == "high"
    if needs_verification:
        d.reasons.append("risk=high → needs_verification")

    difficulty = difficulty_for(d.score, config)
    d.reasons.insert(0, f"rules: task={task}, complexity {d.score:.2f} → {difficulty}")
    return TaskProfile(
        task=task,
        complexity_score=d.score,
        difficulty=difficulty,
        risk=risk,
        needs_verification=needs_verification,
        needs_retrieval=needs_retrieval,
        self_contained=self_contained,
        needs_vision=needs_vision,
        needs_audio=needs_audio,
        needs_doc=needs_doc,
        needs_code=task == "code",
        needs_tool=needs_tool,
        estimator_confidence=d.confidence,
        reasons=d.reasons,
    )


def safer_path(profile: TaskProfile, config: AppConfig) -> TaskProfile:
    """Unsure -> raise complexity one tier (to its cut-off) and say so."""
    if profile.estimator_confidence >= config.estimator.unsure_below:
        return profile
    cut = config.complexity_cutoffs
    raised = {"easy": cut.medium, "medium": cut.large}.get(profile.difficulty)
    if raised is None:  # already hard
        return profile
    new_difficulty = difficulty_for(raised, config)
    reason = (
        f"difficulty unclear (confidence {profile.estimator_confidence:.2f}) → "
        f"raised {profile.difficulty} → {new_difficulty} to protect answer quality"
    )
    return profile.model_copy(
        update={
            "complexity_score": raised,
            "difficulty": new_difficulty,
            "reasons": [*profile.reasons, reason],
        }
    )


class Estimator:
    def __init__(
        self,
        config: AppConfig,
        layers: list[EstimatorLayer] | None = None,
    ):
        self._config = config
        self._layers = list(layers or [])

    async def estimate(self, req: NormalizedRequest) -> tuple[TaskProfile, list[StepResult]]:
        """The final profile + steps for any model calls the layers made."""
        profile = rules_profile(req, self._config)
        steps: list[StepResult] = []
        for layer in self._layers:
            profile, layer_steps = await layer.refine(req, profile)
            steps += layer_steps
        return safer_path(profile, self._config), steps
