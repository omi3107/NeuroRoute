"""Fake clients for tests (D25): scripted replies, token counts, search hits, failures.

No network, no quota. Each `generate` call takes the next item from the script:
a `FakeReply`, a plain string (reply with default token counts), or an
exception instance (raised, e.g. `Timeout("...")` or `RateLimited("...")`).
"""

import asyncio
import hashlib
import math
import re
from dataclasses import dataclass

from neuroroute.providers.base import (
    EmbedDoc,
    GenerateResult,
    Image,
    Message,
    ProviderError,
    RateLimited,
    SearchHit,
    Transcript,
)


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
        *,
        provider: str = "fake",
    ):
        self.provider = provider
        self.model_id = model_id
        self._script = list(script or [])
        self._default = default  # used once the script runs out
        self.calls: list[list[Message]] = []  # what the code under test sent
        self.images: list[list[Image]] = []  # images sent, one list per call that had any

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
        if images:
            self.images.append(list(images))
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


class FakeEmbedder:
    """Deterministic embeddings with no quota (D25): a hashed bag of words,
    L2-normalised, so texts sharing words are close. `calls` records each batch
    of formatted texts sent; `fail_on_call=n` raises RateLimited on call n."""

    provider = "fake"

    def __init__(self, model_id: str, dim: int, *, fail_on_call: int | None = None):
        self.model_id = model_id
        self.dim = dim
        self._fail_on_call = fail_on_call
        self.calls: list[list[str]] = []

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in re.findall(r"\w+", text.lower()):
            h = int.from_bytes(hashlib.sha256(word.encode()).digest()[:8], "big")
            vec[h % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if not norm:
            vec[0] = 1.0  # empty text: still a valid (non-zero) vector
            return vec
        return [x / norm for x in vec]

    def _call(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        if self._fail_on_call == len(self.calls):
            raise RateLimited("fake embedder: rate limited (429)", provider="fake")
        return [self._vector(t) for t in texts]

    async def embed_documents(self, docs: list[EmbedDoc]) -> list[list[float]]:
        return self._call([f"title: {d.title} | text: {d.text}" for d in docs])

    async def embed_query(self, text: str) -> list[float]:
        return self._call([f"query: {text}"])[0]


RerankScriptItem = list[float] | Exception


class FakeReranker:
    """Scripted re-ranker (no HF quota, D25). Each call takes the next item: a list
    of scores, or an exception to raise. Unscripted calls score by shared (crudely stemmed) words.
    `delay_s` makes every call slow (to test the short timeout)."""

    provider = "fake"
    model_id = "fake-reranker"

    def __init__(self, script: list[RerankScriptItem] | None = None, *, delay_s: float = 0):
        self._script = list(script or [])
        self._delay = delay_s
        self.calls: list[tuple[str, list[str]]] = []

    async def rerank(self, query: str, docs: list[str]) -> list[float]:
        self.calls.append((query, list(docs)))
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._script:
            item = self._script.pop(0)
            if isinstance(item, Exception):
                raise item
            return list(item)

        # shared words, crudely stemmed ("blending" ~ "blend"), like a real re-ranker
        def stems(text: str) -> set[str]:
            return {w[:5] for w in re.findall(r"\w+", text.lower())}

        q = stems(query)
        return [float(len(q & stems(d))) for d in docs]


class FakeSpeechToText:
    """Scripted transcripts (or exceptions to raise); then `default`. `calls`
    records the audio bytes the code under test sent."""

    provider = "fake"

    def __init__(
        self,
        script: list[Transcript | Exception] | None = None,
        default: Transcript | None = None,
        model_id: str = "whisper-large-v3-turbo",
    ):
        self.model_id = model_id
        self._script = list(script or [])
        self._default = default or Transcript("ok", language="en")
        self.calls: list[bytes] = []

    async def transcribe(self, audio: bytes, mime_type: str = "audio/wav") -> Transcript:
        self.calls.append(audio)
        item = self._script.pop(0) if self._script else self._default
        if isinstance(item, Exception):
            raise item
        return item
