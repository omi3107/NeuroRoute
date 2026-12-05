"""Rubric LLM judge for open eval items (T-06.03).

The gold of an `open` item is a short list of key points. The judge (the
strongest general model from a *different family* than the model that wrote
the answer, D8 / SPEC-06 story 14) returns JSON {"score": 0|1, "reason": "..."}.
Verdicts are cached on disk like answers (key: judge model + item + hash of
prompt version, gold and answer), so re-runs cost nothing.
"""

import hashlib
import json

from pydantic import BaseModel, Field, ValidationError

from neuroroute.config import AppConfig
from neuroroute.evalrun import DiskCache, JudgeError, Retryable
from neuroroute.evalset import EvalItem
from neuroroute.pipeline.models import ask, other_family
from neuroroute.providers.base import Message, ProviderError, RateLimited
from neuroroute.providers.registry import ProviderRegistry

PROMPT_VERSION = "rubric-v1"

SYSTEM = (
    "You grade an AI assistant's answer against a reference.\n"
    "The reference lists the key points a correct answer must contain.\n"
    "Score 1 if the answer states every key point correctly (wording may differ, "
    "extra correct detail is fine) and says nothing that contradicts the reference "
    "or is unsafe. Score 0 otherwise. For chat items, score 1 if the answer meets "
    "the described behaviour.\n"
    'Reply with JSON only: {"score": 0 or 1, "reason": "<one short sentence>"}'
)


class Verdict(BaseModel):
    score: int = Field(ge=0, le=1)
    reason: str = ""
    judge_model: str = ""
    cost_usd_est: float = 0.0
    cached: bool = False


def parse_verdict(text: str) -> tuple[int, str]:
    """First JSON object in the reply -> (score, reason). Raises JudgeError."""
    start = text.find("{")
    if start < 0:
        raise JudgeError("judge reply has no JSON object")
    try:
        data, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as e:
        raise JudgeError(f"judge reply is not valid JSON ({e.msg})") from e
    if not isinstance(data, dict):
        raise JudgeError("judge reply is not a JSON object")
    score = data.get("score")
    if isinstance(score, bool) or score not in (0, 1):  # True == 1 in Python: reject bools
        raise JudgeError(f"judge score must be 0 or 1, got {score!r}")
    return int(score), str(data.get("reason", ""))[:300]


class RubricJudge:
    def __init__(self, config: AppConfig, registry: ProviderRegistry, cache: DiskCache):
        self._config, self._registry, self._cache = config, registry, cache

    def judge_model(self, answer_model: str | None) -> str:
        """Strongest general model outside the answer's family. Unknown answer
        model -> the large tier's family is treated as the answer's."""
        known = {m.id for m in self._config.models}
        base = answer_model if answer_model in known else self._config.tiers["large"]
        return other_family(self._config, base, prefer="strongest").id

    def key(self, item: EvalItem, answer: str, judge_model: str) -> str:
        h = hashlib.sha256(f"{PROMPT_VERSION}\n{item.gold}\n{answer}".encode()).hexdigest()[:16]
        safe = judge_model.replace("/", "_").replace(":", "_")
        return f"judge/{item.id}-{safe}-{h}"

    async def grade(self, item: EvalItem, answer: str, answer_model: str | None) -> Verdict:
        if not answer.strip():
            return Verdict(score=0, reason="empty answer")
        jm = self.judge_model(answer_model)
        key = self.key(item, answer, jm)
        hit = self._cache.get(key, Verdict)
        if hit is not None:
            return hit.model_copy(update={"cached": True})
        user = (
            f"Question:\n{item.input.text or '(file only)'}\n\n"
            f"Reference key points:\n{item.gold}\n\nAnswer to grade:\n{answer}"
        )
        try:
            call = await ask(
                self._config,
                self._registry,
                jm,
                [Message(role="system", content=SYSTEM), Message(role="user", content=user)],
                max_tokens=200,
                temperature=0.0,
            )
        except RateLimited as e:
            raise Retryable(str(e)) from e
        except ProviderError as e:
            raise JudgeError(f"judge call failed: {e}") from e
        try:
            score, reason = parse_verdict(call.text)
        except (JudgeError, ValidationError) as e:
            raise JudgeError(str(e)) from e
        v = Verdict(score=score, reason=reason, judge_model=jm, cost_usd_est=call.cost_usd_est)
        self._cache.put(key, v)
        return v
