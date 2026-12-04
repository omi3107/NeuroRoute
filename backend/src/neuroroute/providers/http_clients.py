"""Real Gemini, Groq and Tavily (web search) clients over plain HTTP (httpx), no vendor SDKs.

Each call has a timeout and one retry on timeout / 5xx. A 429 is raised at
once as RateLimited: retrying a used-up free quota straight away won't help,
and the fallback chain (T-05.04) moves to another provider instead.
Only the provider registry creates these clients.
"""

import asyncio
import base64
import time
from typing import Any

import httpx

from neuroroute.providers.base import (
    GenerateResult,
    Image,
    Message,
    ProviderError,
    RateLimited,
    SearchHit,
    Timeout,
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

    async def _post(self, url: str, headers: dict, body: dict, timeout: float) -> dict[str, Any]:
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
    ):
        super().__init__(model_id, api_key, base_url=base_url, transport=transport)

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

    async def generate(
        self,
        messages: list[Message],
        *,
        images: list[Image] | None = None,
        max_tokens: int = 1024,
        temperature: float = 0.2,
        timeout: float = 30.0,
    ) -> GenerateResult:
        if images:
            raise self._err(ProviderError, "this model does not take images")
        body = {
            "model": self.model_id,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        start = time.perf_counter()
        data = await self._post(
            "/chat/completions", {"Authorization": f"Bearer {self._api_key}"}, body, timeout
        )
        latency_ms = (time.perf_counter() - start) * 1000
        try:
            text = data["choices"][0]["message"].get("content") or ""
            usage = data.get("usage") or {}
        except (AttributeError, KeyError, IndexError, TypeError) as e:
            raise self._err(ProviderError, f"unexpected response shape: {str(data)[:300]}") from e
        return GenerateResult(
            text=text,
            tokens_in=_count(usage, "prompt_tokens"),
            tokens_out=_count(usage, "completion_tokens"),
            latency_ms=latency_ms,
            provider=self.provider,
            model_id=self.model_id,
        )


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
