"""Small helpers shared by node handlers and the confidence check:
call a model and price the call (shadow cost, D19); pick a model from the
*other* family for second opinions and grading (D8, D11)."""

import math
from dataclasses import dataclass
from typing import Literal

from neuroroute.config import AppConfig, ModelSpec
from neuroroute.cost import shadow_cost
from neuroroute.providers.base import Image, Message
from neuroroute.providers.registry import ProviderRegistry

TIER_RANK = {"small": 0, "medium": 1, "large": 2}


@dataclass(frozen=True)
class ModelCall:
    text: str
    tokens_in: int
    tokens_out: int
    cost_usd_est: float
    provider: str
    model_id: str
    logprob_avg: float | None = None  # mean token log-probability, if the provider gives it
    fallbacks: tuple[dict, ...] = ()  # providers skipped before this one answered (T-05.04)


async def ask(
    config: AppConfig,
    registry: ProviderRegistry,
    model_id: str,
    messages: list[Message],
    *,
    max_tokens: int = 1024,
    temperature: float = 0.2,
    images: list[Image] | None = None,
    role: str | None = None,
    timeout: float = 30.0,
) -> ModelCall:
    """One model call. Raises ProviderError subclasses on failure. With `role`
    (e.g. the tier), `fallbacks.<role>` models are tried if `model_id` fails
    (T-05.04); the call is then named and priced as the model that answered."""
    client = registry.chain(model_id, role) if role else registry.model(model_id)
    r = await client.generate(
        messages, images=images, max_tokens=max_tokens, temperature=temperature, timeout=timeout
    )
    known = {m.id for m in config.models}
    answered = r.model_id if r.model_id in known else model_id
    avg = sum(r.logprobs) / len(r.logprobs) if r.logprobs else None
    return ModelCall(
        text=r.text,
        tokens_in=r.tokens_in,
        tokens_out=r.tokens_out,
        cost_usd_est=shadow_cost(config, answered, r.tokens_in, r.tokens_out).usd,
        provider=r.provider,
        model_id=answered,
        logprob_avg=avg,
        fallbacks=r.fallbacks,
    )


def other_family(
    config: AppConfig, model_id: str, prefer: Literal["cheapest", "strongest"]
) -> ModelSpec:
    """A general model from a different family than `model_id`.
    'cheapest' for second opinions, 'strongest' for grading (verify)."""
    family = config.model(model_id).family
    options = [
        m
        for m in config.models
        if m.family != family and m.skill == "general" and not m.fallback_only and m.checker
    ]
    if not options:
        raise ValueError(f"no general model outside family '{family}' in config")
    if prefer == "cheapest":
        return min(options, key=lambda m: (m.price_in_per_1m + m.price_out_per_1m, m.id))
    return max(options, key=lambda m: (TIER_RANK[m.tier], -m.price_in_per_1m, m.id))


def prob_from_logprob(avg: float) -> float:
    """Mean token log-probability -> 0-1 (geometric-mean token probability)."""
    return max(0.0, min(1.0, math.exp(avg)))
