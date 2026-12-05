"""Provider fallback chain (T-05.04, SPEC-05): one model, several providers.

`FallbackClient` looks like one `ModelClient`. It tries its providers in order
(e.g. Groq -> OpenRouter for the same gpt-oss model) and moves on after a
`Timeout`, `RateLimited` (429) or any other `ProviderError`. Every skipped
provider is recorded in `GenerateResult.fallbacks` so the trace shows it.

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
    ):
        if not clients:
            raise ValueError("FallbackClient needs at least one client")
        self._clients = list(clients)
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._cool_until: dict[int, float] = {}  # client index -> clock time
        first = self._clients[0]
        self.provider = first.provider
        self.model_id = first.model_id

    @property
    def clients(self) -> list[ModelClient]:
        return list(self._clients)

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
        for i in ready + cooling:  # cooling ones last, not away: never fail untried
            client = self._clients[i]
            try:
                r = await client.generate(
                    messages,
                    images=images,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout,
                )
            except ProviderError as e:
                last = e
                if isinstance(e, RateLimited):
                    self._cool_until[i] = self._clock() + self._cooldown_s
                failed.append(
                    {"provider": client.provider, "reason": _reason(e), "detail": str(e)[:200]}
                )
                continue
            self._cool_until.pop(i, None)
            passed_over = [
                {"provider": self._clients[c].provider, "reason": "cooling_down"}
                for c in cooling
                if c != i and not any(f["provider"] == self._clients[c].provider for f in failed)
            ]
            return replace(r, fallbacks=tuple(passed_over + failed))
        assert last is not None
        if len(self._clients) == 1:
            raise last  # no chain: the error stays exactly what the provider said
        tried = ", ".join(f"{f['provider']}: {f['reason']}" for f in failed)
        raise type(last)(
            f"all providers failed for {self.model_id} ({tried}); last: {last}"[:500],
            provider=last.provider,
            model_id=self.model_id,
        )
