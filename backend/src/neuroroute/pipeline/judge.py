"""LLM judge (D2, T-01.07): an estimator layer for requests the rules are unsure about.

Runs only when `estimator_confidence < estimator.unsure_below`, so clear requests
pay nothing. A small, fast model (the small tier, Gemini Flash-Lite) returns a
strict-JSON profile, validated with Pydantic.

Merge: the rules' hard signals win (a keyword is evidence, a guess is not):
- risk only goes up (rules' high stays high; the judge may raise low → high);
- the rules' tool need, retrieval need and specific task (calc/code/summarize/chat) stay;
- the judge supplies complexity, its confidence, and the task when the rules said "qa".

A bad reply (not JSON, wrong fields) or a provider error never breaks the
request: the rules profile is kept and the reason says why. The call is
returned as a `judge` step, so its tokens, shadow cost and ms appear in the trace.
"""

import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from neuroroute.config import AppConfig
from neuroroute.pipeline.estimator import difficulty_for
from neuroroute.pipeline.models import ModelCall, ask
from neuroroute.pipeline.types import NormalizedRequest, StepResult, Task, TaskProfile, ToolNeed
from neuroroute.providers.base import Message, ProviderError
from neuroroute.providers.registry import ProviderRegistry

JUDGE_PROMPT = """You classify a user request for an AI gateway. Do NOT answer it.
Reply with ONLY one JSON object, no other text:
{"task": "qa"|"calc"|"summarize"|"code"|"chat",
 "complexity_score": 0.0-1.0,   // 0 trivial fact, 0.5 some reasoning, 1 expert multi-step
 "risk": "low"|"high",          // high = medical, money/legal, child safety, self-harm
 "needs_retrieval": true|false, // needs the app's own content (lessons, policies, docs)
 "needs_tool": "none"|"calculator"|"web_search"|"clock",
 "confidence": 0.0-1.0}         // how sure you are of this profile"""

SPECIFIC_TASKS = {"calc", "code", "summarize", "chat"}  # rule keywords found these: keep


class JudgeProfile(BaseModel):
    """What the judge must return. Extra keys are ignored; missing / wrong ones fail."""

    model_config = ConfigDict(extra="ignore")

    task: Literal["qa", "calc", "summarize", "code", "chat"]
    complexity_score: float = Field(ge=0, le=1)
    risk: Literal["low", "high"]
    needs_retrieval: bool
    needs_tool: ToolNeed
    confidence: float = Field(ge=0, le=1)


def parse_judge_reply(text: str) -> JudgeProfile:
    """First {...} in the reply (tolerates ```json fences and text after it, even
    text with braces) -> validated profile. Raises ValueError with a short reason."""
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in reply")
    try:
        data, _ = json.JSONDecoder().raw_decode(text, start)  # stops at the object's end
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON ({e.msg})") from e
    try:
        return JudgeProfile.model_validate(data)
    except ValidationError as e:
        bad = ", ".join(str(err["loc"][0]) for err in e.errors() if err["loc"])
        raise ValueError(f"wrong fields: {bad or 'not an object'}") from e


def merge(rules: TaskProfile, judge: JudgeProfile, config: AppConfig, model_id: str) -> TaskProfile:
    """Rules' hard signals win; the judge fills in what the rules couldn't tell."""
    risk = "high" if "high" in (rules.risk, judge.risk) else "low"
    task: Task = rules.task if rules.task in SPECIFIC_TASKS else judge.task
    needs_tool = rules.needs_tool if rules.needs_tool != "none" else judge.needs_tool
    needs_retrieval = rules.needs_retrieval or judge.needs_retrieval
    score = round(judge.complexity_score, 2)
    difficulty = difficulty_for(score, config)

    changes = [f"complexity {rules.complexity_score:.2f} → {score:.2f} ({difficulty})"]
    if task != rules.task:
        changes.append(f"task {rules.task} → {task}")
    if risk != rules.risk:
        changes.append("risk low → high")
    if needs_tool != rules.needs_tool:
        changes.append(f"tool → {needs_tool}")
    if needs_retrieval and not rules.needs_retrieval:
        changes.append("needs_retrieval")
    changes.append(f"confidence {rules.estimator_confidence:.2f} → {judge.confidence:.2f}")
    reasons = [*rules.reasons, f"LLM judge ({model_id}): " + ", ".join(changes)]
    needs_verification = risk == "high"
    if needs_verification and not rules.needs_verification:
        reasons.append("risk=high (judge) → needs_verification")

    return rules.model_copy(
        update={
            "task": task,
            "complexity_score": score,
            "difficulty": difficulty,
            "risk": risk,
            "needs_verification": needs_verification,
            "needs_retrieval": needs_retrieval,
            "needs_tool": needs_tool,
            "needs_code": task == "code",
            "estimator_confidence": round(judge.confidence, 2),
            "reasons": reasons,
        }
    )


class JudgeLayer:
    """EstimatorLayer: refine an unsure rules profile with a small LLM."""

    def __init__(self, config: AppConfig, registry: ProviderRegistry):
        self._config = config
        self._registry = registry

    async def refine(
        self, req: NormalizedRequest, profile: TaskProfile
    ) -> tuple[TaskProfile, list[StepResult]]:
        cut = self._config.estimator.unsure_below
        if profile.estimator_confidence >= cut:
            return profile, []  # rules are sure enough: no call, no cost

        why = f"estimator confidence {profile.estimator_confidence:.2f} < {cut:.2f} → LLM judge"
        profile = profile.model_copy(update={"reasons": [*profile.reasons, why]})
        model_id = self._config.helper
        start = time.perf_counter()
        call: ModelCall | None = None
        error: str | None = None
        try:
            call = await ask(
                self._config,
                self._registry,
                model_id,
                [Message("system", JUDGE_PROMPT), Message("user", req.text)],
                max_tokens=200,
                temperature=0.0,
                role="helper",
            )
            new = merge(profile, parse_judge_reply(call.text), self._config, model_id)
        except (ProviderError, ValueError) as e:
            error = str(e)
            kind = "call failed" if isinstance(e, ProviderError) else "bad reply"
            note = f"judge {kind} ({error}) → kept rules profile"
            new = profile.model_copy(update={"reasons": [*profile.reasons, note]})

        step = StepResult(
            plan_index=-1,
            node_id="judge",
            type="judge",
            output=new.model_dump(
                include={"task", "complexity_score", "risk", "estimator_confidence"}
            )
            if error is None
            else {"error": error, "raw": call.text[:300] if call else None},
            tokens_in=call.tokens_in if call else 0,
            tokens_out=call.tokens_out if call else 0,
            cost_usd_est=call.cost_usd_est if call else 0.0,
            ms=round((time.perf_counter() - start) * 1000, 2),
            provider=call.provider if call else None,
            model_id=call.model_id if call else model_id,
            error=error,
        )
        return new, [step]
