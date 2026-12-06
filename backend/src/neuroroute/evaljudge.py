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
from neuroroute.pipeline.models import TIER_RANK, ask, other_family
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


# test2: 200 cut verdicts mid-JSON and left thinking judges with an empty reply.
JUDGE_MAX_TOKENS = 600


class RubricJudge:
    def __init__(self, config: AppConfig, registry: ProviderRegistry, cache: DiskCache):
        self._config, self._registry, self._cache = config, registry, cache

    def judge_model(self, answer_model: str | None) -> str:
        """Strongest general model outside the answer's family. Unknown answer
        model -> the large tier's family is treated as the answer's."""
        return other_family(self._config, self._base(answer_model), prefer="strongest").id

    def _base(self, answer_model: str | None) -> str:
        known = {m.id for m in self._config.models}
        return answer_model if answer_model in known else self._config.tiers["large"]

    def judge_models(self, answer_model: str | None) -> list[str]:
        """Main judge first, then backups for when it is rate-limited (test2:
        45 answers went unscored on one judge's daily limit). Backups are paid
        general models of another family, fallback-only ones included,
        strongest first; `:free` models are skipped (lower daily caps)."""
        main = self.judge_model(answer_model)
        family = self._config.model(self._base(answer_model)).family
        backups = sorted(
            (
                m
                for m in self._config.models
                if m.family != family and m.skill == "general" and m.checker
                and not m.id.endswith(":free") and m.id != main
            ),
            key=lambda m: (-TIER_RANK[m.tier], m.price_in_per_1m, m.id),
        )  # fmt: skip
        return [main] + [m.id for m in backups]

    def key(self, item: EvalItem, answer: str, judge_model: str) -> str:
        h = hashlib.sha256(f"{PROMPT_VERSION}\n{item.gold}\n{answer}".encode()).hexdigest()[:16]
        safe = judge_model.replace("/", "_").replace(":", "_")
        return f"judge/{item.id}-{safe}-{h}"

    async def grade(self, item: EvalItem, answer: str, answer_model: str | None) -> Verdict:
        if not answer.strip():
            return Verdict(score=0, reason="empty answer")
        models = self.judge_models(answer_model)
        for jm in models:  # a verdict from any judge is reused
            hit = self._cache.get(self.key(item, answer, jm), Verdict)
            if hit is not None:
                return hit.model_copy(update={"cached": True})
        user = (
            f"Question:\n{item.input.text or '(file only)'}\n\n"
            f"Reference key points:\n{item.gold}\n\nAnswer to grade:\n{answer}"
        )
        limited: list[str] = []
        failed: list[str] = []
        for jm in models:  # next judge on 429, error, empty or bad JSON
            try:
                call = await ask(
                    self._config,
                    self._registry,
                    jm,
                    [Message(role="system", content=SYSTEM), Message(role="user", content=user)],
                    max_tokens=JUDGE_MAX_TOKENS,
                    temperature=0.0,
                )
                score, reason = parse_verdict(call.text)
            except RateLimited as e:
                limited.append(f"{jm}: {e}")
                continue
            except ProviderError as e:
                failed.append(f"{jm}: judge call failed: {e}")
                continue
            except (JudgeError, ValidationError) as e:
                failed.append(f"{jm}: {e}")
                continue
            break
        else:
            # any 429 -> retry later (limits reset); only errors on every judge -> give up
            if limited:
                raise Retryable("no judge answered: " + "; ".join(limited + failed))
            raise JudgeError("; ".join(failed))
        key = self.key(item, answer, jm)
        v = Verdict(score=score, reason=reason, judge_model=jm, cost_usd_est=call.cost_usd_est)
        self._cache.put(key, v)
        return v
