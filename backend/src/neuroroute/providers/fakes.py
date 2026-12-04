"""Fake clients for tests (D25): scripted replies, token counts, search hits, failures.

No network, no quota. Each `generate` call takes the next item from the script:
a `FakeReply`, a plain string (reply with default token counts), or an
exception instance (raised, e.g. `Timeout("...")` or `RateLimited("...")`).
"""

from dataclasses import dataclass

from neuroroute.providers.base import GenerateResult, Image, Message, ProviderError, SearchHit


@dataclass(frozen=True)
class FakeReply:
    text: str
    tokens_in: int = 10
    tokens_out: int = 5
    latency_ms: float = 1.0
    logprobs: list[float] | None = None


ScriptItem = FakeReply | str | Exception


class FakeModelClient:
    provider = "fake"

    def __init__(
        self,
        model_id: str,
        script: list[ScriptItem] | None = None,
        default: ScriptItem | None = None,
    ):
        self.model_id = model_id
        self._script = list(script or [])
        self._default = default  # used once the script runs out
        self.calls: list[list[Message]] = []  # what the code under test sent

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult:
        self.calls.append(list(messages))
        if self._script:
            item = self._script.pop(0)
        elif self._default is not None:
            item = self._default
        else:
            raise ProviderError(
                f"fake/{self.model_id}: script exhausted",
                provider=self.provider,
                model_id=self.model_id,
            )
        if isinstance(item, Exception):
            raise item
        if isinstance(item, str):
            item = FakeReply(item)
        return GenerateResult(
            text=item.text,
            tokens_in=item.tokens_in,
            tokens_out=item.tokens_out,
            latency_ms=item.latency_ms,
            provider=self.provider,
            model_id=self.model_id,
            logprobs=item.logprobs,
        )


SearchScriptItem = list[SearchHit] | Exception


class FakeWebSearch:
    """Scripted web search (no Tavily quota, D25). Each call takes the next item:
    a list of hits, or an exception to raise. Unscripted calls return no hits."""

    def __init__(self, script: list[SearchScriptItem] | None = None):
        self._script = list(script or [])
        self.calls: list[tuple[str, int]] = []  # (query, max_results) the code sent

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        self.calls.append((query, max_results))
        item = self._script.pop(0) if self._script else []
        if isinstance(item, Exception):
            raise item
        return list(item)
