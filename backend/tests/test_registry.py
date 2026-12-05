import re
from pathlib import Path

import httpx
import pytest

import neuroroute
from neuroroute.config import Secrets
from neuroroute.providers.base import Message, ModelClient, ProviderError, RateLimited, Timeout
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.fallback import FallbackClient
from neuroroute.providers.http_clients import (
    CloudflareClient,
    GeminiClient,
    GroqClient,
    NimClient,
    OpenRouterClient,
)
from neuroroute.providers.registry import build_registry, fake_registry

LITE = "gemini-3.5-flash-lite"  # the Gemini client under test (no longer a tier, D60)

HI = [Message("user", "hi")]


async def test_fake_registry_gives_a_client_per_tier(config):
    reg = fake_registry(config, {config.tiers["small"]: [FakeReply("4", 12, 3)]})
    small = reg.for_tier("small")
    assert isinstance(small, ModelClient)
    res = await small.generate(HI)
    assert (res.text, res.tokens_in, res.tokens_out) == ("4", 12, 3)
    assert res.model_id == config.tiers["small"]
    assert (await reg.for_tier("large").generate(HI)).text == "ok"  # default reply
    assert reg.for_skill("vision").model_id == "gemini-3.6-flash"


async def test_fake_records_calls_and_raises_scripted_failures(config):
    mid = config.tiers["medium"]
    reg = fake_registry(config, {mid: [Timeout("slow"), RateLimited("429"), "fine"]}, default=None)
    client = reg.model(mid)
    with pytest.raises(Timeout):
        await client.generate(HI)
    with pytest.raises(RateLimited):
        await client.generate(HI)
    assert (await client.generate(HI)).text == "fine"
    with pytest.raises(ProviderError, match="exhausted"):
        await client.generate(HI)
    assert len(client.calls) == 4
    # Timeout and RateLimited are ProviderErrors, so one except catches all three.
    assert issubclass(Timeout, ProviderError) and issubclass(RateLimited, ProviderError)


def test_real_registry_builds_right_client_per_tier(config):
    reg = build_registry(config, Secrets(_env_file=None, gemini_api_key="g", groq_api_key="q"))
    assert isinstance(reg.for_tier("small").inner, NimClient)  # paced (D65), Lightning on NIM (D67)
    assert isinstance(reg.model("gemini-3.5-flash-lite").inner, GeminiClient)
    assert type(reg.for_tier("medium").inner) is GroqClient
    # role chain: the tier's model, then the free OpenRouter fallback (T-05.04)
    chain = reg.chain(config.tiers["large"], "large")
    assert isinstance(chain, FallbackClient)
    main, nim, cf, free = chain.clients
    assert type(main.inner) is GroqClient and isinstance(free.inner, OpenRouterClient)
    assert isinstance(nim.inner, NimClient) and isinstance(cf.inner, CloudflareClient)
    assert free.model_id == "nvidia/nemotron-3-ultra-550b-a55b:free"
    assert reg.for_tier("large").model_id == "openai/gpt-oss-120b"


# --- Real clients, network replaced by httpx.MockTransport (no quota used) ---


def _registry(config, handler):
    secrets = Secrets(_env_file=None, gemini_api_key="g", groq_api_key="q", openrouter_api_key="o")
    return build_registry(config, secrets, transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    monkeypatch.setattr("neuroroute.providers.http_clients.RETRY_DELAY_S", 0)


async def test_groq_parses_reply_and_tokens(config):
    def handler(req: httpx.Request):
        assert req.headers["authorization"] == "Bearer q"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Paris"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 7},
            },
        )

    res = await _registry(config, handler).for_tier("medium").generate(HI)
    assert (res.text, res.tokens_in, res.tokens_out, res.provider) == ("Paris", 20, 7, "groq")


async def test_gemini_parses_reply_and_counts_thinking_tokens(config):
    def handler(req: httpx.Request):
        assert req.headers["x-goog-api-key"] == "g"
        assert "gemini-3.5-flash-lite:generateContent" in req.url.path
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Par"}, {"text": "is"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 9,
                    "candidatesTokenCount": 2,
                    "thoughtsTokenCount": 30,
                },
            },
        )

    res = await _registry(config, handler).model(LITE).generate(HI)
    assert (res.text, res.tokens_in, res.tokens_out) == ("Paris", 9, 32)


async def test_429_maps_to_rate_limited_without_retry(config):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(429)

    with pytest.raises(RateLimited):
        await _registry(config, handler).for_tier("medium").generate(HI)
    assert len(calls) == 1  # no retry


async def test_timeout_maps_to_timeout_after_one_retry(config):
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(Timeout):
        await _registry(config, handler).model(LITE).generate(HI)
    assert len(calls) == 2  # first try + one retry


async def test_5xx_retries_once_then_succeeds(config):
    replies = [
        httpx.Response(503),
        httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {}}),
    ]
    res = await _registry(config, lambda req: replies.pop(0)).for_tier("large").generate(HI)
    assert res.text == "ok"


async def test_4xx_and_missing_key_are_provider_errors(config):
    with pytest.raises(ProviderError, match="404"):
        await (
            _registry(config, lambda r: httpx.Response(404, text="no model"))
            .for_tier("large")
            .generate(HI)
        )
    reg = build_registry(config, Secrets(_env_file=None))
    with pytest.raises(ProviderError, match="API key not set"):
        await reg.model(LITE).generate(HI)


def test_only_the_registry_constructs_provider_clients():
    src = Path(neuroroute.__file__).parent
    pattern = re.compile(r"\b(GeminiClient|GroqClient|OpenRouterClient|FallbackClient)\(")
    offenders = [
        p.relative_to(src).as_posix()
        for p in src.rglob("*.py")
        if p.name not in {"registry.py", "http_clients.py", "fallback.py"}
        and pattern.search(p.read_text("utf-8"))
    ]
    assert offenders == []


# --- Edge cases (SPEC-00 review) ---


async def test_null_usage_counts_as_zero_tokens(config):
    groq = {"choices": [{"message": {"content": "hi"}}], "usage": None}
    res = (
        await _registry(config, lambda r: httpx.Response(200, json=groq))
        .for_tier("medium")
        .generate(HI)
    )
    assert (res.text, res.tokens_in, res.tokens_out) == ("hi", 0, 0)
    gem = {
        "candidates": [{"content": {"parts": [{"text": "hi"}]}}],
        "usageMetadata": {"promptTokenCount": 4, "thoughtsTokenCount": None},
    }
    res = await _registry(config, lambda r: httpx.Response(200, json=gem)).model(LITE).generate(HI)
    assert (res.tokens_in, res.tokens_out) == (4, 0)


async def test_gemini_blocked_prompt_names_the_reason(config):
    body = {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {}}
    with pytest.raises(ProviderError, match="blocked.*SAFETY"):
        await _registry(config, lambda r: httpx.Response(200, json=body)).model(LITE).generate(HI)


async def test_gemini_no_text_names_the_finish_reason(config):
    # Thinking used the whole output budget: candidate has no parts.
    body = {"candidates": [{"content": {"role": "model"}, "finishReason": "MAX_TOKENS"}]}
    with pytest.raises(ProviderError, match="no answer.*MAX_TOKENS"):
        await _registry(config, lambda r: httpx.Response(200, json=body)).model(LITE).generate(HI)


async def test_gemini_needs_a_non_system_message(config):
    calls = []
    reg = _registry(config, lambda r: calls.append(r) or httpx.Response(500))
    with pytest.raises(ProviderError, match="no user message"):
        await reg.model(LITE).generate([Message("system", "be nice")])
    assert calls == []  # failed before any network call


async def test_gemini_sends_thinking_level_only_when_configured(config):
    import json

    bodies = {}

    def handler(req: httpx.Request):
        bodies[req.url.path] = json.loads(req.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "x"}]}}]})

    reg = _registry(config, handler)
    await reg.for_skill("vision").generate(HI)  # gemini-3.6-flash: thinking_level in config
    await reg.model(LITE).generate(HI)  # flash-lite: none set -> provider default
    vision, small = (bodies[p] for p in sorted(bodies, key=lambda p: "lite" in p))
    assert vision["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "thinkingConfig" not in small["generationConfig"]


def test_thinking_level_must_be_known(config):
    from pydantic import ValidationError

    from neuroroute.config import ModelSpec

    spec = config.model("gemini-3.6-flash").model_dump()
    with pytest.raises(ValidationError):
        ModelSpec.model_validate({**spec, "thinking_level": "off"})
