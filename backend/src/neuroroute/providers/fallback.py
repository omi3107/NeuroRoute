"""Fallback chain (T-05.04, SPEC-05): several clients that look like one.

`FallbackClient` looks like one `ModelClient`. It tries its clients in order
and moves on after a
`Timeout`, `RateLimited` (429) or any other `ProviderError`. Two uses (registry):
- same model on another provider (`ModelSpec.backups`): `report_as` = the config
  model id, so the trace and price stay that model's;
- a role chain: the tier's model, then `fallbacks.<role>` models (e.g. free
  OpenRouter models); the answering model's own id is reported.
Every skipped client is recorded in `GenerateResult.fallbacks` so the trace shows it.

Time budget: the whole chain shares the caller's `timeout`. Each attempt gets
only the time left, so a fallback never makes a step slower than one timeout; a
fast failure (e.g. 429) leaves nearly all of it to the next. Under
`MIN_ATTEMPT_S` left -> stop with `Timeout`. With `attempt_s`, an attempt that
still has another client after it gets at most `attempt_s` (T-06.07 v3): a hung
provider fails over instead of eating the whole step. The last one gets all left.

Cool-down: a provider that said 429 is skipped for `cooldown_s` (in-process,
best effort: each server worker keeps its own map; correctness never depends on
it). If every provider is cooling down, they are tried anyway, in order, so a
request is never failed without trying.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import replace

from neuroroute.providers.base import (
    GenerateResult,
    Image,
    Message,
    ModelClient,
    ProviderError,
    RateLimited,
    Timeout,
)

Clock = Callable[[], float]
MIN_ATTEMPT_S = 1.0  # less time than this left: don't start another attempt


def _reason(e: ProviderError) -> str:
    if isinstance(e, RateLimited):
        return "rate_limited"
    if isinstance(e, Timeout):
        return "timeout"
    return "error"


class FallbackClient:
    def __init__(
        self,
        clients: Sequence[ModelClient],
        *,
        cooldown_s: float = 30.0,
        clock: Clock = time.monotonic,
        report_as: str | None = None,
        attempt_s: float | None = None,
    ):
        if not clients:
            raise ValueError("FallbackClient needs at least one client")
        self._clients = list(clients)
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._cool_until: dict[int, float] = {}  # client index -> clock time
        first = self._clients[0]
        self._report_as = report_as
        self._attempt_s = attempt_s
        self.provider = first.provider
        self.model_id = report_as or first.model_id

    @property
    def clients(self) -> list[ModelClient]:
        return list(self._clients)

    def _id(self, client: ModelClient) -> str:
        return self._report_as or client.model_id

    def _attempt_timeout(self, left: float, *, last_one: bool) -> float:
        if self._attempt_s is None or last_one:
            return left
        return min(left, self._attempt_s)

    def _cooling(self, i: int) -> bool:
        return self._cool_until.get(i, 0.0) > self._clock()

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult:
        cooling = [i for i in range(len(self._clients)) if self._cooling(i)]
        ready = [i for i in range(len(self._clients)) if i not in cooling]
        failed: list[dict] = []
        last: ProviderError | None = None
        deadline = self._clock() + timeout
        order = ready + cooling  # cooling ones last: never fail untried
        for n, i in enumerate(order):
            client = self._clients[i]
            left = deadline - self._clock()
            if n > 0 and left < MIN_ATTEMPT_S:
                tried = ", ".join(f"{f['model_id']} @ {f['provider']}" for f in failed)
                raise Timeout(
                    f"fallback time budget ({timeout:g}s) used up after: {tried}"[:500],
                    provider=client.provider,
                    model_id=self.model_id,
                )
            try:
                r = await client.generate(
                    messages,
                    images=images,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=self._attempt_timeout(left, last_one=n == len(order) - 1),
                )
            except ProviderError as e:
                last = e
                if isinstance(e, RateLimited):
                    self._cool_until[i] = self._clock() + self._cooldown_s
                failed.append(
                    {
                        "model_id": self._id(client),
                        "provider": client.provider,
                        "reason": _reason(e),
                        "detail": str(e)[:200],
                    }
                )
                continue
            self._cool_until.pop(i, None)
            passed_over = [
                {
                    "model_id": self._id(self._clients[c]),
                    "provider": self._clients[c].provider,
                    "reason": "cooling_down",
                }
                for c in cooling
                if c != i and not any(f["provider"] == self._clients[c].provider for f in failed)
            ]
            # inner chains (backups) report their own skips first
            done = (*r.fallbacks, *passed_over, *failed)
            if self._report_as:
                return replace(r, model_id=self._report_as, fallbacks=done)
            return replace(r, fallbacks=done)
        assert last is not None
        if len(self._clients) == 1:
            raise last  # no chain: the error stays exactly what the provider said
        tried = ", ".join(f"{f['model_id']} @ {f['provider']}: {f['reason']}" for f in failed)
        raise type(last)(
            f"all providers failed for {self.model_id} ({tried}); last: {last}"[:500],
            provider=last.provider,
            model_id=self.model_id,
        )
