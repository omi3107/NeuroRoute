"""Provider fallback chain (T-05.04): order, cool-down, trace, all-fail. Fakes and
httpx.MockTransport only (D25)."""

import json

import httpx
import pytest
import yaml

from neuroroute.config import DEFAULT_CONFIG_PATH, ConfigError, Secrets, load_config
from neuroroute.providers.base import Message, ProviderError, RateLimited, Timeout
from neuroroute.providers.fakes import FakeModelClient
from neuroroute.providers.fallback import FallbackClient
from neuroroute.providers.registry import build_registry, fake_registry
from tests.conftest import no_db_app

HI = [Message("user", "hi")]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _chain(*scripts, cooldown_s=30.0, clock=None):
    fakes = [
        FakeModelClient("m", list(script), None, provider=name)
        for name, script in zip(["groq", "openrouter", "third"], scripts, strict=False)
    ]
    return FallbackClient(fakes, cooldown_s=cooldown_s, clock=clock or Clock()), fakes


# --- order -------------------------------------------------------------------------


async def test_first_provider_answers_backup_never_called():
    chain, (groq, backup) = _chain(["hello"], ["unused"])
    r = await chain.generate(HI)
    assert (r.text, r.provider, r.fallbacks) == ("hello", "groq", ())
    assert backup.calls == []


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (RateLimited("429"), "rate_limited"),
        (Timeout("slow"), "timeout"),
        (ProviderError("500"), "error"),
    ],
)
async def test_failure_moves_to_next_provider_and_says_why(error, reason):
    chain, _ = _chain([error], ["from backup"])
    r = await chain.generate(HI)
    assert (r.text, r.provider) == ("from backup", "openrouter")
    (fb,) = r.fallbacks
    assert fb["provider"] == "groq" and fb["reason"] == reason and fb["detail"]


async def test_three_providers_tried_in_order():
    chain, fakes = _chain([Timeout("a")], [RateLimited("b")], ["third answers"])
    r = await chain.generate(HI)
    assert r.provider == "third"
    assert [f["provider"] for f in r.fallbacks] == ["groq", "openrouter"]
    assert all(len(f.calls) == 1 for f in fakes)


async def test_all_fail_raises_last_error_type_naming_every_provider():
    chain, _ = _chain([Timeout("slow")], [RateLimited("429 too")])
    with pytest.raises(RateLimited) as e:
        await chain.generate(HI)
    assert "groq: timeout" in str(e.value) and "openrouter: rate_limited" in str(e.value)


async def test_single_client_chain_raises_provider_error_unchanged():
    err = Timeout("exact")
    chain = FallbackClient([FakeModelClient("m", [err], None)])
    with pytest.raises(Timeout) as e:
        await chain.generate(HI)
    assert e.value is err


def test_empty_chain_rejected():
    with pytest.raises(ValueError):
        FallbackClient([])


async def test_arguments_passed_to_every_provider():
    seen = []

    class Spy(FakeModelClient):
        async def generate(self, messages, **kw):
            seen.append(kw)
            return await super().generate(messages, **kw)

    a = Spy("m", [Timeout("x")], None, provider="groq")
    b = Spy("m", ["ok"], None, provider="openrouter")
    await FallbackClient([a, b]).generate(HI, max_tokens=7, temperature=0.9, timeout=3)
    assert all(k["max_tokens"] == 7 and k["temperature"] == 0.9 for k in seen) and len(seen) == 2


# --- cool-down ------------------------------------------------------------------------


async def test_429_cools_provider_down_then_it_is_skipped():
    clock = Clock()
    chain, (groq, backup) = _chain([RateLimited("429")], ["a", "b"], clock=clock)
    await chain.generate(HI)
    clock.t += 10  # still cooling (30 s)
    r = await chain.generate(HI)
    assert r.provider == "openrouter" and len(groq.calls) == 1  # groq not hammered
    assert r.fallbacks == ({"provider": "groq", "reason": "cooling_down"},)


async def test_after_cooldown_provider_is_tried_again():
    clock = Clock()
    chain, (groq, _) = _chain([RateLimited("429"), "groq back"], ["a"], clock=clock)
    await chain.generate(HI)
    clock.t += 31
    r = await chain.generate(HI)
    assert (r.provider, r.text, r.fallbacks) == ("groq", "groq back", ())


async def test_timeout_does_not_cool_down():
    clock = Clock()
    chain, (groq, _) = _chain([Timeout("slow"), "groq ok"], ["a"], clock=clock)
    await chain.generate(HI)
    r = await chain.generate(HI)
    assert r.provider == "groq" and len(groq.calls) == 2


async def test_all_cooling_still_tried_in_order_never_failed_untried():
    clock = Clock()
    chain, (groq, backup) = _chain(
        [RateLimited("1"), "groq recovered"], [RateLimited("2")], clock=clock
    )
    with pytest.raises(RateLimited):
        await chain.generate(HI)
    r = await chain.generate(HI)  # both cooling: tried anyway, groq first
    assert r.provider == "groq" and r.text == "groq recovered"


async def test_cooling_provider_is_last_resort_when_ready_ones_fail():
    clock = Clock()
    chain, (groq, backup) = _chain([RateLimited("1"), "groq ok"], ["b", Timeout("x")], clock=clock)
    await chain.generate(HI)  # groq 429 -> cooling; backup answers "b"
    r = await chain.generate(HI)  # backup times out -> cooling groq tried last
    assert r.provider == "groq"
    assert [f["reason"] for f in r.fallbacks] == ["timeout"]


async def test_zero_cooldown_means_no_skipping():
    chain, (groq, _) = _chain([RateLimited("1"), "groq ok"], ["b"], cooldown_s=0)
    await chain.generate(HI)
    assert (await chain.generate(HI)).provider == "groq"


# --- config + real clients ---------------------------------------------------------------


def _cfg_file(tmp_path, mutate):
    data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    mutate(data)
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


@pytest.mark.parametrize(
    "backups",
    [
        [{"provider": "nvidia", "id": "x"}],  # unknown provider
        [{"provider": "groq", "id": "x"}],  # same as the main provider
        [{"provider": "openrouter", "id": "a"}, {"provider": "openrouter", "id": "b"}],
        [{"provider": "openrouter"}],  # no id
    ],
)
def test_bad_backups_rejected(tmp_path, backups):
    def mutate(d):
        d["models"][1]["backups"] = backups

    with pytest.raises(ConfigError, match="models.1"):
        load_config(_cfg_file(tmp_path, mutate))


def test_negative_cooldown_rejected(tmp_path):
    with pytest.raises(ConfigError, match="provider_cooldown_s"):
        load_config(_cfg_file(tmp_path, lambda d: d.update(provider_cooldown_s=-1)))


async def test_real_groq_429_then_openrouter_answers(config):
    sent = []

    def handler(req):
        sent.append(req)
        if req.url.host == "api.groq.com":
            return httpx.Response(429)
        body = {"choices": [{"message": {"content": "hi from OR"}}], "usage": {}}
        return httpx.Response(200, json=body)

    secrets = Secrets(_env_file=None, groq_api_key="q", openrouter_api_key="or-key")
    reg = build_registry(config, secrets, transport=httpx.MockTransport(handler))
    r = await reg.for_tier("medium").generate(HI)
    assert (r.text, r.provider) == ("hi from OR", "openrouter")
    or_req = sent[-1]
    assert str(or_req.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert or_req.headers["Authorization"] == "Bearer or-key"
    assert json.loads(or_req.content)["model"] == "openai/gpt-oss-20b:free"


def test_models_without_backups_are_plain_clients(config):
    reg = build_registry(config, Secrets(_env_file=None))
    assert not isinstance(reg.for_tier("small"), FallbackClient)  # Gemini: no backup


# --- API: trace + controller ---------------------------------------------------------------


def _post(config, reg, text):
    from fastapi.testclient import TestClient

    with TestClient(no_db_app(config, reg)) as client:
        return client.post("/v1/infer", json={"app_id": "support_bot", "text": text})


TEXT = (
    "Compare the trade-offs between a monolith and microservices for a small team, "
    "and explain step by step which one you would choose and why."
)


def test_text_routes_to_a_groq_model_with_a_backup(config):
    from neuroroute.pipeline.estimator import rules_profile
    from neuroroute.pipeline.normalizer import Normalizer
    from neuroroute.pipeline.types import InferRequest

    req = Normalizer(config).normalize(InferRequest(app_id="support_bot", text=TEXT))
    assert rules_profile(req, config).complexity_score >= config.complexity_cutoffs.large
    assert config.model(config.tiers["large"]).backups


def test_api_groq_429_openrouter_answers_trace_shows_fallback(config):
    large = config.tiers["large"]
    reg = fake_registry(
        config,
        {large: [RateLimited("429")], f"openrouter:{large}:free": ["Monolith first."]},
        default="Monolith first.",
        backups=True,
    )
    r = _post(config, reg, TEXT)
    assert r.status_code == 200
    gen = next(s for s in r.json()["trace"]["steps"] if s["type"] == "generate")
    assert gen["provider"] == "openrouter" and gen["model_id"] == large and gen["error"] is None
    assert gen["fallbacks"] == [
        {"model_id": large, "provider": "groq", "reason": "rate_limited", "detail": "429"}
    ]
    assert gen["cost_usd_est"] >= 0  # priced as the config model


def test_api_all_providers_fail_node_error_and_controller_escalates(config):
    large = config.tiers["large"]
    # plan 0: Groq 429 + OpenRouter down -> generate node error;
    # the controller re-plans and the next try answers
    reg = fake_registry(
        config,
        {large: [RateLimited("429")], f"openrouter:{large}:free": [ProviderError("down")]},
        default="Monolith first.",
        backups=True,
    )
    r = _post(config, reg, TEXT)
    body = r.json()
    assert r.status_code == 200 and body["answer"] == "Monolith first."
    plans = body["trace"]["plans"]
    first_gen = next(
        s for s in body["trace"]["steps"] if s["type"] == "generate" and s["plan_index"] == 0
    )
    assert "all providers failed" in first_gen["error"]
    assert len(plans) >= 2  # controller re-planned instead of failing the request
