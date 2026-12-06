"""D67 final providers: NVIDIA NIM + Cloudflare Workers AI clients, fallback
chains per role, image routing, and Groq token pacing (8K TPM, 200K per day).
Network is httpx.MockTransport; no quota used (D25)."""

import json

import httpx
import pytest

from neuroroute.config import ConfigError, Secrets, load_config
from neuroroute.pipeline.executor import vision_chain
from neuroroute.providers.base import (
    GenerateResult,
    Image,
    Message,
    ProviderError,
    RateLimited,
    Timeout,
)
from neuroroute.providers.fakes import FakeModelClient, FakeReply
from neuroroute.providers.http_clients import CloudflareClient, GroqClient, NimClient
from neuroroute.providers.pacing import Paced, RpmLimiter, TokenLimiter
from neuroroute.providers.registry import build_registry, fake_registry
from tests.test_fallback import _cfg_file
from tests.test_pacing import Clock

HI = [Message("user", "hi")]
NIM_SMALL = "nvidia/nemotron-3.5-lightning-30b-a3b"
NIM_ULTRA = "nvidia/nemotron-3-ultra-550b-a55b"
NIM_VL = "nvidia/nemotron-3.5-super-vl-120b-a12b"
CF_SCOUT = "@cf/meta/llama-4-scout-17b-16e-instruct"
CF_MISTRAL = "@cf/mistralai/mistral-small-3.1-24b-instruct"
CF_LLAMA = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
OK = {"choices": [{"message": {"content": "Paris"}}],
      "usage": {"prompt_tokens": 11, "completion_tokens": 3}}  # fmt: skip


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    monkeypatch.setattr("neuroroute.providers.http_clients.RETRY_DELAY_S", 0)


def _reg(config, handler, **keys):
    keys = keys or {"nvidia_api_key": "nv", "cloudflare_api_token": "cf",
                    "cloudflare_account_id": "acc123"}  # fmt: skip
    return build_registry(config, Secrets(_env_file=None, **keys),
                          transport=httpx.MockTransport(handler))  # fmt: skip


# --- clients -----------------------------------------------------------------------


async def test_nim_client_calls_nvidia_endpoint_and_parses(config):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=OK)

    r = await _reg(config, handler).model(NIM_SMALL).generate(HI)
    assert (r.text, r.tokens_in, r.tokens_out, r.provider) == ("Paris", 11, 3, "nvidia_nim")
    assert str(seen[0].url) == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer nv"
    assert json.loads(seen[0].content)["model"] == NIM_SMALL


async def test_cloudflare_client_puts_account_in_url_and_model_id_verbatim(config):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json=OK)

    r = await _reg(config, handler).model(CF_LLAMA).generate(HI)
    assert r.provider == "cloudflare" and r.model_id == CF_LLAMA
    assert str(seen[0].url) == (
        "https://api.cloudflare.com/client/v4/accounts/acc123/ai/v1/chat/completions"
    )
    assert seen[0].headers["authorization"] == "Bearer cf"
    assert json.loads(seen[0].content)["model"] == CF_LLAMA


@pytest.mark.parametrize(
    "model,keys,match",
    [
        (NIM_SMALL, {"cloudflare_api_token": "cf"}, "API key not set"),
        (CF_LLAMA, {"cloudflare_account_id": "acc"}, "API key not set"),
        (CF_LLAMA, {"cloudflare_api_token": "cf"}, "CLOUDFLARE_ACCOUNT_ID"),
    ],
)
async def test_missing_key_or_account_fails_without_a_network_call(config, model, keys, match):
    calls = []
    reg = _reg(config, lambda req: calls.append(req) or httpx.Response(200, json=OK), **keys)
    with pytest.raises(ProviderError, match=match):
        await reg.model(model).generate(HI)
    assert calls == []


@pytest.mark.parametrize("model", [NIM_SMALL, CF_MISTRAL])
async def test_429_is_rate_limited_at_once(config, model):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(429)

    with pytest.raises(RateLimited):
        await _reg(config, handler).model(model).generate(HI)
    assert len(calls) == 1


@pytest.mark.parametrize("model", [NIM_ULTRA, CF_SCOUT])
async def test_timeout_retries_once_then_raises_timeout(config, model):
    calls = []

    def handler(req):
        calls.append(req)
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(Timeout):
        await _reg(config, handler).model(model).generate(HI)
    assert len(calls) == 2


@pytest.mark.parametrize("body", [{"choices": []}, {"result": "x"}, {"choices": [None]}])
async def test_bad_response_shape_is_a_provider_error(config, body):
    reg = _reg(config, lambda req: httpx.Response(200, json=body))
    with pytest.raises(ProviderError, match="unexpected response shape"):
        await reg.model(NIM_SMALL).generate(HI)


async def test_cloudflare_payment_required_is_a_clear_error(config):
    """A paid-plan-only model on a free account: a 4xx is not retried."""
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(403, json={"errors": [{"message": "paid plan required"}]})

    with pytest.raises(ProviderError, match="HTTP 403"):
        await _reg(config, handler).model(CF_SCOUT).generate(HI)
    assert len(calls) == 1


@pytest.mark.parametrize("model", [NIM_VL, CF_MISTRAL])
async def test_vision_fallbacks_send_images_as_data_urls(config, model):
    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        return httpx.Response(200, json=OK)

    await (
        _reg(config, handler)
        .model(model)
        .generate([Message("user", "colour?")], images=[Image(b"\x89PNG", "image/png")])
    )
    (user,) = sent[0]["messages"]
    assert user["content"][1]["image_url"]["url"] == "data:image/png;base64,iVBORw=="


async def test_groq_text_model_refuses_images():
    with pytest.raises(ProviderError, match="does not take images"):
        await GroqClient("m", "k").generate(HI, images=[Image(b"x", "image/png")])


def test_client_classes_match_provider_names():
    assert NimClient.provider == "nvidia_nim" and CloudflareClient.provider == "cloudflare"


# --- chains per role (D67) ------------------------------------------------------------


def _chain_ids(reg, model_id, role):
    client = reg.chain(model_id, role)
    return [c.model_id for c in getattr(client, "clients", [client])]


def test_fallback_order_per_role_matches_d67():
    cfg = load_config()
    reg = fake_registry(cfg)
    assert _chain_ids(reg, cfg.tiers["small"], "small") == [
        NIM_SMALL,
        "gemini-3.5-flash-lite",
        CF_SCOUT,
        "nvidia/nemotron-3.5-lightning:free",
    ]
    assert _chain_ids(reg, cfg.tiers["medium"], "medium") == [
        "openai/gpt-oss-20b",
        CF_MISTRAL,
        "google/gemma-4-31b-it:free",
    ]
    assert _chain_ids(reg, cfg.tiers["large"], "large") == [
        "openai/gpt-oss-120b",
        NIM_ULTRA,
        CF_LLAMA,
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ]
    assert _chain_ids(reg, cfg.helper, "helper") == [
        cfg.tiers["small"], "gemini-3.5-flash-lite", CF_MISTRAL]  # fmt: skip
    assert vision_chain(cfg, reg) == [
        "gemini-3.6-flash", NIM_VL, CF_MISTRAL, "nvidia/nemotron-3.5-super-vl:free"]  # fmt: skip


def test_main_tiers_have_a_real_shadow_price():
    cfg = load_config()
    for tier, mid in cfg.tiers.items():
        assert cfg.model(mid).price_out_per_1m > 0, tier
    for m in cfg.models:  # NIM / Cloudflare fallbacks are priced as published, never 0
        if m.provider in ("nvidia_nim", "cloudflare"):
            assert m.price_in_per_1m > 0 and m.price_out_per_1m > 0, m.id


def test_image_input_only_goes_to_models_that_take_images():
    cfg = load_config()
    assert all(cfg.model(m).takes_images for m in vision_chain(cfg, fake_registry(cfg)))
    assert not cfg.model(CF_LLAMA).takes_images


def test_config_rejects_a_text_only_model_as_vision_fallback(tmp_path):
    def mutate(d):
        d["fallbacks"]["vision"].append(CF_LLAMA)

    with pytest.raises(ConfigError, match="does not take images"):
        load_config(_cfg_file(tmp_path, mutate))


async def test_helper_call_falls_back_when_helper_model_fails():
    from neuroroute.pipeline.models import ask

    cfg = load_config()
    limited = {cfg.helper: [RateLimited("429")], "gemini-3.5-flash-lite": [RateLimited("429")]}
    reg = fake_registry(cfg, limited | {CF_MISTRAL: ["YES"]})
    call = await ask(cfg, reg, cfg.helper, HI, role="helper")
    assert (call.text, call.model_id) == ("YES", CF_MISTRAL)
    assert call.cost_usd_est >= 0 and call.fallbacks[0]["reason"] == "rate_limited"


# --- Groq token pacing (8K TPM, 200K/day) ----------------------------------------------


def tokens(tpm, clock, tpd=None, max_wait=None, day=lambda: "d1"):
    return TokenLimiter(tpm, tpd, clock=clock.now, sleep=clock.sleep, day=day, max_wait_s=max_wait)


async def test_tokens_under_the_minute_budget_never_wait():
    c = Clock()
    lim = tokens(1000, c)
    for _ in range(4):
        await lim.reserve(250)
    assert c.slept == []


async def test_tokens_over_budget_wait_until_enough_leave_the_window():
    c = Clock()
    lim = tokens(1000, c)
    await lim.reserve(600)  # t=0
    c.t = 10
    await lim.reserve(300)  # t=10, 900 used
    c.t = 20
    await lim.reserve(500)  # needs the t=0 call gone: waits to t=60
    assert c.slept == [40.0]


async def test_settle_frees_unused_reservation():
    c = Clock()
    lim = tokens(1000, c)
    e = await lim.reserve(900)  # prompt + max_tokens cap
    lim.settle(e, 200)  # real usage was small
    await lim.reserve(700)
    assert c.slept == [] and lim.used_today == 900


async def test_call_bigger_than_the_minute_budget_goes_alone():
    c = Clock()
    lim = tokens(1000, c)
    await lim.reserve(1500)  # empty window: allowed, else it would never run
    await lim.reserve(10)  # waits for the big one to leave
    assert c.slept == [60.0]


async def test_daily_budget_used_is_rate_limited_at_once_so_fallback_takes_over():
    c = Clock()
    lim = tokens(10_000, c, tpd=1000)
    await lim.reserve(800)
    with pytest.raises(RateLimited, match="daily token budget"):
        await lim.reserve(300)
    assert c.slept == []


async def test_daily_budget_resets_on_a_new_utc_day():
    c = Clock()
    today = ["d1"]
    lim = tokens(10_000, c, tpd=1000, day=lambda: today[0])
    await lim.reserve(900)
    today[0] = "d2"
    await lim.reserve(900)
    assert lim.used_today == 900


async def test_token_wait_longer_than_max_wait_is_rate_limited():
    c = Clock()
    lim = tokens(1000, c, max_wait=5)
    await lim.reserve(1000)
    with pytest.raises(RateLimited, match="tokens/min"):
        await lim.reserve(10)


@pytest.mark.parametrize("bad", [(0, None), (10, 0)])
def test_bad_token_limits_rejected(bad):
    with pytest.raises(ValueError):
        TokenLimiter(*bad)


async def test_paced_generate_reserves_estimate_then_settles_real_tokens():
    c = Clock()
    inner = FakeModelClient("m", [FakeReply("a", 40, 10)])
    tok = tokens(5000, c)
    client = Paced(inner, RpmLimiter(100, clock=c.now, sleep=c.sleep), ("generate",), tokens=tok)
    r = await client.generate([Message("user", "x" * 400)], max_tokens=300)
    assert isinstance(r, GenerateResult)
    assert tok.used_today == 50  # 101 + 300 reserved, settled to 40 + 10


def _paced(c, script, tok, rpm=100):
    inner = FakeModelClient("m", script)
    lim = RpmLimiter(rpm, clock=c.now, sleep=c.sleep)
    return Paced(inner, lim, ("generate",), tokens=tok), lim


async def test_timeout_keeps_its_reservation():
    c = Clock()
    tok = tokens(5000, c)
    client, _ = _paced(c, [Timeout("slow")], tok)
    with pytest.raises(Timeout):
        await client.generate(HI, max_tokens=100)
    assert tok.used_today > 0  # conservative: the provider may have counted it


async def test_429_refunds_the_reservation():
    c = Clock()
    tok = tokens(5000, c)
    client, _ = _paced(c, [RateLimited("429")], tok)
    with pytest.raises(RateLimited):
        await client.generate(HI, max_tokens=100)
    assert tok.used_today == 0  # refused: nothing counted


async def test_full_daily_budget_does_not_use_up_a_request_slot():
    c = Clock()
    tok = tokens(5000, c, tpd=10)
    client, lim = _paced(c, ["a"], tok, rpm=1)
    with pytest.raises(RateLimited, match="daily"):
        await client.generate(HI, max_tokens=100)
    await lim.acquire()  # the only slot is still free
    assert c.slept == []


async def test_settle_after_utc_day_change_counts_for_the_new_day():
    c = Clock()
    today = ["d1"]
    tok = tokens(10_000, c, tpd=5000, day=lambda: today[0])
    e = await tok.reserve(900)
    today[0] = "d2"
    tok.settle(e, 300)
    assert tok.used_today == 300


def test_daily_token_limit_needs_a_minute_limit():
    from neuroroute.config import Pacing

    with pytest.raises(ValueError, match="without token_limits"):
        Pacing(daily_token_limits={"groq:x": 100})


def test_registry_token_paces_groq_models_only(config):
    reg = build_registry(config, Secrets(_env_file=None))
    groq = reg.model("openai/gpt-oss-120b")
    assert groq.tokens is not None and groq.tokens.tpm == 7200 and groq.tokens.tpd == 180_000
    assert reg.model("openai/gpt-oss-20b").tokens is not groq.tokens  # per model
    assert reg.model(NIM_SMALL).tokens is None
    assert reg.speech_to_text.tokens is None


# --- smoke fix: reasoning model out of tokens, NIM thinking switch -----------------


async def test_empty_answer_cut_off_by_token_cap_is_an_error_so_fallback_runs(config):
    body = {"choices": [{"message": {"content": "", "reasoning_content": "hmm..."},
                         "finish_reason": "length"}],
            "usage": {"prompt_tokens": 88, "completion_tokens": 1024}}  # fmt: skip
    reg = _reg(config, lambda req: httpx.Response(200, json=body))
    with pytest.raises(ProviderError, match="token cap"):
        await reg.model(NIM_ULTRA).generate(HI)


async def test_cut_off_answer_with_text_is_still_returned(config):
    body = {"choices": [{"message": {"content": "Paris is"}, "finish_reason": "length"}]}
    r = await _reg(config, lambda req: httpx.Response(200, json=body)).model(NIM_ULTRA).generate(HI)
    assert r.text == "Paris is"


async def test_lightning_runs_with_thinking_off_on_nim(config):
    """Smoke run: with thinking on, Lightning spent all 1024 tokens reasoning
    (empty answer, 7 s). Off: 2.3 s, right answer (one real call, 6 Dec)."""
    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        return httpx.Response(200, json=OK)

    reg = _reg(config, handler)
    await reg.model(NIM_SMALL).generate(HI)
    await reg.model(NIM_ULTRA).generate(HI)
    assert sent[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "chat_template_kwargs" not in sent[1]  # provider default


def test_thinking_switch_only_for_nim_models(tmp_path):
    def mutate(d):
        next(m for m in d["models"] if m["provider"] == "groq")["thinking"] = False

    with pytest.raises(ConfigError, match="thinking"):
        load_config(_cfg_file(tmp_path, mutate))


# --- D77: Qwen on Groq (label stand-in for the medium tier) ----------------------


async def test_groq_qwen_hides_its_thinking_trace():
    """Qwen on Groq puts <think>...</think> in the answer unless asked not to."""
    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        return httpx.Response(200, json=OK)

    t = httpx.MockTransport(handler)
    await GroqClient("qwen/qwen3.8-27b", "k", transport=t).generate(HI)
    await GroqClient("openai/gpt-oss-20b", "k", transport=t).generate(HI)
    assert sent[0]["reasoning_format"] == "hidden"
    assert "reasoning_format" not in sent[1]
