"""Provider interfaces: the one shape every outside AI service has to fit.

The rest of the code only sees these types, never a provider's own API.
"""

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class Image:
    data: bytes
    mime_type: str = "image/png"


@dataclass(frozen=True)
class GenerateResult:
    text: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    provider: str
    model_id: str
    logprobs: list[float] | None = None
    # providers skipped before this one answered (T-05.04): {provider, reason, detail}
    fallbacks: tuple[dict, ...] = ()


# --- Typed errors: callers handle these three, never a provider's own errors ---


class ProviderError(Exception):
    """Any provider failure (bad response, 5xx, missing key...)."""

    def __init__(self, message: str, *, provider: str = "", model_id: str = ""):
        super().__init__(message)
        self.provider = provider
        self.model_id = model_id


class Timeout(ProviderError):
    """The call took longer than its timeout."""


class RateLimited(ProviderError):
    """Provider said 429 (free-tier quota or rate limit)."""


# --- Role interfaces ---


@runtime_checkable
class ModelClient(Protocol):
    provider: str
    model_id: str

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult: ...


# Declared now so the registry has one slot per role; real clients and
# fakes arrive in the specs that need them (SPEC-02, SPEC-03, SPEC-04).


@dataclass(frozen=True)
class EmbedDoc:
    """A chunk to embed. `title` = where it sits (e.g. its heading trail)."""

    title: str
    text: str


@runtime_checkable
class Embedder(Protocol):
    """Text -> vector (D28). Documents and queries are embedded differently
    (asymmetric retrieval), so they have separate calls."""

    model_id: str
    dim: int

    async def embed_documents(self, docs: list[EmbedDoc]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    """Scores how relevant each doc is to the query (higher = better), one per doc."""

    model_id: str

    async def rerank(self, query: str, docs: list[str]) -> list[float]: ...


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str


class WebSearch(Protocol):
    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]: ...


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None = None  # ISO 639-1 code when the provider says
    duration_s: float | None = None


class SpeechToText(Protocol):
    model_id: str
    provider: str

    async def transcribe(self, audio: bytes, mime_type: str = "audio/wav") -> Transcript: ...
