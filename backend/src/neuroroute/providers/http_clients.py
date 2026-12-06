"""Real model clients (Gemini, Groq, OpenRouter, NVIDIA NIM, Cloudflare) and Tavily
(web search), Cohere, Whisper over plain HTTP (httpx), no vendor SDKs.

Each call has a timeout and one retry on timeout / 5xx. A 429 is raised at
once as RateLimited: retrying a used-up free quota straight away won't help,
and the fallback chain (T-05.04) moves to another provider instead.
Only the provider registry creates these clients.
"""

import asyncio
import base64
import math
import time
from typing import Any

import httpx

from neuroroute.providers.base import (
    EmbedDoc,
    GenerateResult,
    Image,
    Message,
    ProviderError,
    RateLimited,
    SearchHit,
    Timeout,
    Transcript,
)

RETRY_DELAY_S = 0.5


def _count(usage: dict, *keys: str) -> int:
    """Sum token counts; a missing or null count is 0."""
    return sum(int(usage.get(k) or 0) for k in keys)


class _HttpClient:
    provider = ""

    def __init__(
        self,
        model_id: str,
        api_key: str | None,
        *,
        base_url: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.model_id = model_id
        self._api_key = api_key
        self._base_url = base_url
        self._transport = transport  # tests pass httpx.MockTransport; None = real network

    def _err(self, cls: type[ProviderError], msg: str) -> ProviderError:
        return cls(
            f"{self.provider}/{self.model_id}: {msg}",
            provider=self.provider,
            model_id=self.model_id,
        )

    async def _post(
        self, url: str, headers: dict, body: dict, timeout: float, *, files: dict | None = None
    ) -> dict[str, Any]:
        """JSON body, or multipart form fields + `files` when files are given."""
        if not self._api_key:
            raise self._err(ProviderError, "API key not set (see .env.example)")
        last: ProviderError | None = None
        for attempt in range(2):  # first try + one retry
            if attempt:
                await asyncio.sleep(RETRY_DELAY_S)
            try:
                async with httpx.AsyncClient(
                    base_url=self._base_url, timeout=timeout, transport=self._transport
                ) as http:
                    if files:
                        resp = await http.post(url, headers=headers, data=body, files=files)
                    else:
                        resp = await http.post(url, headers=headers, json=body)
            except httpx.TimeoutException:
                last = self._err(Timeout, f"timed out after {timeout}s")
                continue
            except httpx.HTTPError as e:
                last = self._err(ProviderError, f"network error: {type(e).__name__}")
                continue
            if resp.status_code == 429:
                raise self._err(RateLimited, "rate limited (429)")
            if resp.status_code in (432, 433):  # Tavily: plan / pay-as-you-go credits used up
                raise self._err(RateLimited, f"quota used up ({resp.status_code})")
            if resp.status_code >= 500:
                last = self._err(ProviderError, f"server error {resp.status_code}")
                continue
            if resp.status_code >= 400:
                # 4xx is our fault (bad model id, bad request): retrying won't fix it.
                raise self._err(ProviderError, f"HTTP {resp.status_code}: {resp.text[:300]}")
            try:
                return resp.json()
            except ValueError as e:
                raise self._err(ProviderError, "response is not JSON") from e
        assert last is not None
        raise last


class GeminiClient(_HttpClient):
    provider = "gemini"

    def __init__(
        self,
        model_id,
        api_key,
        *,
        transport=None,
        base_url="https://generativelanguage.googleapis.com",
        thinking_level: str | None = None,
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)
        self._thinking_level = thinking_level  # None = model default

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult:
        system = [m.content for m in messages if m.role == "system"]
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        if not contents:
            # Gemini rejects a request with no turns; fail here, not with an HTTP 400.
            raise self._err(ProviderError, "no user message to send")
        if images:
            # Images go with the last user turn.
            contents[-1]["parts"] += [
                {
                    "inline_data": {
                        "mime_type": im.mime_type,
                        "data": base64.b64encode(im.data).decode(),
                    }
                }
                for im in images
            ]
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if self._thinking_level:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": self._thinking_level}
        if system:
            body["systemInstruction"] = {"parts": [{"text": "\n".join(system)}]}

        start = time.perf_counter()
        data = await self._post(
            f"/v1beta/models/{self.model_id}:generateContent",
            {"x-goog-api-key": self._api_key or ""},
            body,
            timeout,
        )
        latency_ms = (time.perf_counter() - start) * 1000
        try:
            candidates = data.get("candidates") or []
            if not candidates:
                reason = (data.get("promptFeedback") or {}).get("blockReason", "unknown")
                raise self._err(ProviderError, f"prompt blocked (blockReason={reason})")
            parts = (candidates[0].get("content") or {}).get("parts")
            if not parts:
                # e.g. thinking used the whole output budget (MAX_TOKENS), or SAFETY.
                reason = candidates[0].get("finishReason", "unknown")
                raise self._err(ProviderError, f"no answer text (finishReason={reason})")
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            usage = data.get("usageMetadata") or {}
        except (AttributeError, KeyError, IndexError, TypeError) as e:
            raise self._err(ProviderError, f"unexpected response shape: {str(data)[:300]}") from e
        return GenerateResult(
            text=text,
            tokens_in=_count(usage, "promptTokenCount"),
            # Thinking tokens are billed as output, so count them.
            tokens_out=_count(usage, "candidatesTokenCount", "thoughtsTokenCount"),
            latency_ms=latency_ms,
            provider=self.provider,
            model_id=self.model_id,
        )


class GroqClient(_HttpClient):
    """Groq speaks the OpenAI chat-completions format."""

    provider = "groq"

    def __init__(
        self, model_id, api_key, *, transport=None, base_url="https://api.groq.com/openai/v1"
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)

    def _messages(self, messages: list[Message], images: list[Image] | None) -> list[dict]:
        if images:
            raise self._err(ProviderError, "this model does not take images")
        return [{"role": m.role, "content": m.content} for m in messages]

    def _extra_body(self) -> dict:
        """Provider-specific request fields. Qwen: keep the thinking trace out of
        the answer text (Groq's reasoning_format), so only the answer is graded."""
        return {"reasoning_format": "hidden"} if self.model_id.startswith("qwen/") else {}

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult:
        body = {
            "model": self.model_id,
            "messages": self._messages(messages, images),
            "max_tokens": max_tokens,
            "temperature": temperature,
            **self._extra_body(),
        }
        start = time.perf_counter()
        data = await self._post(
            "/chat/completions", {"Authorization": f"Bearer {self._api_key}"}, body, timeout
        )
        latency_ms = (time.perf_counter() - start) * 1000
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
            usage = data.get("usage") or {}
        except (AttributeError, KeyError, IndexError, TypeError) as e:
            raise self._err(ProviderError, f"unexpected response shape: {str(data)[:300]}") from e
        if not text.strip() and choice.get("finish_reason") == "length":
            # A reasoning model spent the whole cap thinking: no answer, so the
            # fallback chain moves on (smoke run 6 Dec).
            raise self._err(ProviderError, f"empty answer: hit the {max_tokens} token cap")
        return GenerateResult(
            text=text,
            tokens_in=_count(usage, "prompt_tokens"),
            tokens_out=_count(usage, "completion_tokens"),
            latency_ms=latency_ms,
            provider=self.provider,
            model_id=self.model_id,
        )


class _OpenAIVisionClient(GroqClient):
    """OpenAI chat-completions format that also takes images: they go on the last
    user message as base64 data URLs (vision fallbacks). Only models that take
    images are listed in `fallbacks.vision` (config checks it)."""

    def _messages(self, messages: list[Message], images: list[Image] | None) -> list[dict]:
        out: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
        if not images:
            return out
        last_user = max((i for i, m in enumerate(messages) if m.role == "user"), default=None)
        if last_user is None:
            raise self._err(ProviderError, "images need a user message")
        parts: list[dict] = [{"type": "text", "text": messages[last_user].content}]
        for img in images:
            url = f"data:{img.mime_type};base64,{base64.b64encode(img.data).decode()}"
            parts.append({"type": "image_url", "image_url": {"url": url}})
        out[last_user] = {"role": "user", "content": parts}
        return out


class OpenRouterClient(_OpenAIVisionClient):
    """OpenRouter (T-05.04 fallback): OpenAI chat-completions format."""

    provider = "openrouter"

    def __init__(
        self, model_id, api_key, *, transport=None, base_url="https://openrouter.ai/api/v1"
    ):
        super().__init__(model_id, api_key, transport=transport, base_url=base_url)


class NimClient(_OpenAIVisionClient):
    """NVIDIA NIM API catalog (D67): OpenAI chat-completions format."""

    provider = "nvidia_nim"

    def __init__(
        self,
        model_id,
        api_key,
        *,
        transport=None,
        base_url="https://integrate.api.nvidia.com/v1",
        thinking: bool | None = None,
    ):
        super().__init__(model_id, api_key, transport=transport, base_url=base_url)
        self._thinking = thinking  # None = the model's default

    def _extra_body(self) -> dict:
        if self._thinking is None:
            return {}
        return {"chat_template_kwargs": {"enable_thinking": self._thinking}}


class CloudflareClient(_OpenAIVisionClient):
    """Cloudflare Workers AI (D67), its OpenAI-compatible endpoint. The URL holds
    the account id, so a missing account id fails like a missing key."""

    provider = "cloudflare"

    def __init__(self, model_id, api_key, *, account_id: str | None, transport=None):
        base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
        super().__init__(model_id, api_key, transport=transport, base_url=base_url)
        self._account_id = account_id

    async def _post(self, url, headers, body, timeout, *, files=None):
        if not self._account_id:
            raise self._err(ProviderError, "CLOUDFLARE_ACCOUNT_ID not set (see .env.example)")
        return await super()._post(url, headers, body, timeout, files=files)


class TavilyClient(_HttpClient):
    """Web search (D15), Tavily free tier. Basic depth: 1 credit per search."""

    provider = "tavily"

    def __init__(
        self,
        api_key,
        *,
        timeout: float = 8.0,
        transport=None,
        base_url="https://api.tavily.com",
    ):
        super().__init__("search", api_key, base_url=base_url, transport=transport)
        self._timeout = timeout

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        body = {"query": query, "max_results": max_results, "search_depth": "basic"}
        data = await self._post(
            "/search", {"Authorization": f"Bearer {self._api_key}"}, body, self._timeout
        )
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            raise self._err(ProviderError, f"unexpected response shape: {str(data)[:300]}")
        # Skip broken items instead of failing the whole search; null title/content -> "".
        return [
            SearchHit(title=r.get("title") or "", url=r["url"], snippet=r.get("content") or "")
            for r in results
            if isinstance(r, dict) and isinstance(r.get("url"), str)
        ]


class GeminiEmbedder(_HttpClient):
    """Gemini embeddings (D28) via `batchEmbedContents`.

    gemini-embedding-2 takes no `taskType`: the task goes in the text instead
    (Gemini embeddings guide, checked 5 Dec 2026): documents as
    "title: … | text: …", queries as "task: search result | query: …".
    Vectors are L2-normalised here too, so cosine search works for any model/dim.
    """

    provider = "gemini"
    BATCH = 100  # texts per request

    def __init__(
        self,
        model_id: str,
        api_key: str | None,
        *,
        dim: int,
        timeout: float = 30.0,
        transport=None,
        base_url="https://generativelanguage.googleapis.com",
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)
        self.dim = dim
        self._timeout = timeout

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.BATCH):
            batch = texts[i : i + self.BATCH]
            body = {
                "requests": [
                    {
                        "model": f"models/{self.model_id}",
                        "content": {"parts": [{"text": t}]},
                        "outputDimensionality": self.dim,
                    }
                    for t in batch
                ]
            }
            data = await self._post(
                f"/v1beta/models/{self.model_id}:batchEmbedContents",
                {"x-goog-api-key": self._api_key or ""},
                body,
                self._timeout,
            )
            try:
                vectors = [[float(x) for x in e["values"]] for e in data["embeddings"]]
            except (KeyError, TypeError, ValueError) as e:
                msg = f"unexpected response shape: {str(data)[:300]}"
                raise self._err(ProviderError, msg) from e
            if len(vectors) != len(batch) or any(len(v) != self.dim for v in vectors):
                raise self._err(ProviderError, f"expected {len(batch)} vectors of dim {self.dim}")
            out += [_normalise(v) for v in vectors]
        return out

    async def embed_documents(self, docs: list[EmbedDoc]) -> list[list[float]]:
        return await self._embed([f"title: {d.title or 'none'} | text: {d.text}" for d in docs])

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([f"task: search result | query: {text}"]))[0]


def _normalise(v: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v] if norm else v


class CohereReranker(_HttpClient):
    """Cohere Rerank v2 (D40): `POST /v2/rerank` with {model, query, documents}.
    Reply: results[{index, relevance_score}] sorted by relevance; scores are mapped
    back to input order. Any failure is a typed error; the caller falls back to
    the local re-ranker."""

    provider = "cohere"

    def __init__(
        self,
        model_id: str,
        api_key: str | None,
        *,
        timeout: float = 2.0,
        transport=None,
        base_url="https://api.cohere.com",
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)
        self._timeout = timeout

    async def rerank(self, query: str, docs: list[str]) -> list[float]:
        body = {"model": self.model_id, "query": query, "documents": docs}
        data = await self._post(
            "/v2/rerank", {"Authorization": f"Bearer {self._api_key}"}, body, self._timeout
        )
        scores: list[float | None] = [None] * len(docs)
        try:
            for r in data["results"]:
                scores[int(r["index"])] = float(r["relevance_score"])
        except (KeyError, IndexError, TypeError, ValueError) as e:
            msg = f"unexpected response shape: {str(data)[:300]}"
            raise self._err(ProviderError, msg) from e
        if any(s is None for s in scores):
            raise self._err(ProviderError, f"expected {len(docs)} scores")
        return [s for s in scores if s is not None]


# Whisper's verbose_json gives the language as an English name ("english").
_LANG_CODES = {
    "english": "en",
    "hindi": "hi",
    "marathi": "mr",
    "tamil": "ta",
    "telugu": "te",
    "bengali": "bn",
    "gujarati": "gu",
    "kannada": "kn",
    "malayalam": "ml",
    "punjabi": "pa",
    "urdu": "ur",
    "spanish": "es",
    "french": "fr",
    "german": "de",
    "japanese": "ja",
    "chinese": "zh",
    "arabic": "ar",
    "russian": "ru",
    "portuguese": "pt",
    "italian": "it",
}


class GroqWhisper(_HttpClient):
    """Groq speech-to-text (OpenAI transcriptions format, multipart upload)."""

    provider = "groq"

    def __init__(
        self, model_id, api_key, *, transport=None, base_url="https://api.groq.com/openai/v1"
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)

    def _messages(self, messages: list[Message], images: list[Image] | None) -> list[dict]:
        if images:
            raise self._err(ProviderError, "this model does not take images")
        return [{"role": m.role, "content": m.content} for m in messages]

    async def transcribe(
        self, audio: bytes, mime_type: str = "audio/wav", *, timeout: float = 30.0
    ) -> Transcript:
        data = await self._post(
            "/audio/transcriptions",
            {"Authorization": f"Bearer {self._api_key}"},
            {"model": self.model_id, "response_format": "verbose_json", "temperature": "0"},
            timeout,
            files={"file": ("audio.wav", audio, mime_type)},
        )
        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            raise self._err(ProviderError, f"unexpected response shape: {str(data)[:300]}")
        lang = str(data.get("language") or "").strip().lower() or None
        if lang and len(lang) > 2:
            lang = _LANG_CODES.get(lang)  # unknown name -> None (field promises ISO 639-1)
        duration = data.get("duration")
        return Transcript(
            text=data["text"].strip(),
            language=lang,
            duration_s=float(duration) if isinstance(duration, int | float) else None,
        )
