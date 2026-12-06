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


async def test_attempt_cap_only_while_a_fallback_is_left():
    """T-06.07 v3: a hung provider gets attempt_s, the last one gets all time left."""
    seen = []

    class Spy(FakeModelClient):
        async def generate(self, messages, **kw):
            seen.append(kw["timeout"])
            return await super().generate(messages, **kw)

    a = Spy("m", [Timeout("hung")], None, provider="groq")
    b = Spy("m", ["ok"], None, provider="openrouter")
    r = await FallbackClient([a, b], attempt_s=12, clock=Clock()).generate(HI, timeout=30)
    assert r.text == "ok" and seen == [12, 30]  # fake clock: no time passes
    seen.clear()
    c = Spy("m", ["ok"], None, provider="third")
    await FallbackClient([c], attempt_s=12).generate(HI, timeout=30)  # alone: no cap
    assert seen == [30]


async def test_attempt_cap_never_exceeds_time_left_and_cooling_last_gets_all():
    seen = []

    class Spy(FakeModelClient):
        async def generate(self, messages, **kw):
            seen.append(kw["timeout"])
            return await super().generate(messages, **kw)

    # short caller timeout: the cap never lengthens it
    a = Spy("m", [Timeout("x")], None, provider="groq")
    b = Spy("m", ["ok"], None, provider="openrouter")
    await FallbackClient([a, b], attempt_s=12, clock=Clock()).generate(HI, timeout=5)
    assert seen == [5, 5]
    # a cooling client tried last gets all the time left, not the cap
    seen.clear()
    clock = Clock()
    c = Spy("m", [RateLimited("429"), "ok"], None, provider="groq")
    d = Spy("m", [Timeout("hung"), Timeout("hung")], None, provider="openrouter")
    chain = FallbackClient([c, d], attempt_s=12, clock=clock)
    with pytest.raises(ProviderError):
        await chain.generate(HI, timeout=30)  # c 429 -> cooling; d times out
    seen.clear()
    r = await chain.generate(HI, timeout=30)  # order now d (ready), then c (cooling)
    assert r.text == "ok" and seen == [12, 30]


# --- cool-down ------------------------------------------------------------------------


async def test_429_cools_provider_down_then_it_is_skipped():
    clock = Clock()
    chain, (groq, backup) = _chain([RateLimited("429")], ["a", "b"], clock=clock)
    await chain.generate(HI)
    clock.t += 10  # still cooling (30 s)
    r = await chain.generate(HI)
    assert r.provider == "openrouter" and len(groq.calls) == 1  # groq not hammered
    assert r.fallbacks == ({"model_id": "m", "provider": "groq", "reason": "cooling_down"},)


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
        i = next(n for n, m in enumerate(d["models"]) if m["id"] == "openai/gpt-oss-20b")
        d["models"][i]["backups"] = backups

    with pytest.raises(ConfigError, match=r"models\.\d"):
        load_config(_cfg_file(tmp_path, mutate))


def test_negative_cooldown_rejected(tmp_path):
    with pytest.raises(ConfigError, match="provider_cooldown_s"):
        load_config(_cfg_file(tmp_path, lambda d: d.update(provider_cooldown_s=-1)))


def test_tier_cannot_be_a_fallback_only_model(tmp_path):
    def mutate(d):
        small = next(m for m in d["models"] if m["id"] == d["tiers"]["small"])
        small["fallback_only"] = True

    with pytest.raises(ConfigError, match="tiers.small"):
        load_config(_cfg_file(tmp_path, mutate))


def test_fallback_entries_must_be_known_models(tmp_path):
    with pytest.raises(ConfigError, match="fallbacks.small"):
        load_config(_cfg_file(tmp_path, lambda d: d["fallbacks"].update(small=["nope"])))


def test_free_models_are_never_second_opinion_or_grader(config):
    from neuroroute.pipeline.models import other_family

    free = {m.id for m in config.models if m.fallback_only}
    assert free  # the free OpenRouter models are configured
    for m in config.models:
        if m.fallback_only:
            continue
        for prefer in ("cheapest", "strongest"):
            assert other_family(config, m.id, prefer).id not in free
    assert all(not config.model(mid).fallback_only for mid in config.tiers.values())


def test_every_role_has_a_free_fallback(config):
    for role in ("small", "medium", "large", "vision"):
        chain = config.fallbacks[role]
        assert any(config.model(m).price_out_per_1m == 0 for m in chain), role


async def test_same_model_backup_reports_config_model(config):
    a = FakeModelClient("x", [RateLimited("429")], None, provider="groq")
    b = FakeModelClient("x:elsewhere", ["ok"], None, provider="openrouter")
    r = await FallbackClient([a, b], report_as="x").generate(HI)
    assert (r.model_id, r.provider) == ("x", "openrouter")
    assert r.fallbacks[0]["model_id"] == "x"


async def test_registry_chain_is_cached_so_cooldown_is_shared(config):
    reg = fake_registry(config)
    large = config.tiers["large"]
    assert reg.chain(large, "large") is reg.chain(large, "large")
    assert reg.chain(large, "no_such_role") is reg.model(large)  # no fallbacks: plain client


async def test_real_groq_429_then_free_openrouter_model_answers(config):
    sent = []

    def handler(req):
        sent.append(req)
        if req.url.host == "api.groq.com":
            return httpx.Response(429)
        body = {"choices": [{"message": {"content": "hi from OR"}}], "usage": {}}
        return httpx.Response(200, json=body)

    secrets = Secrets(_env_file=None, groq_api_key="q", openrouter_api_key="or-key")
    reg = build_registry(config, secrets, transport=httpx.MockTransport(handler))
    r = await reg.chain(config.tiers["large"], "large").generate(HI)
    assert (r.text, r.provider) == ("hi from OR", "openrouter")
    or_req = sent[-1]
    assert str(or_req.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert or_req.headers["Authorization"] == "Bearer or-key"
    assert json.loads(or_req.content)["model"] == "nvidia/nemotron-3-ultra-550b-a55b:free"


# --- API: trace + controller ---------------------------------------------------------------


def _post(config, reg, text):
    from fastapi.testclient import TestClient

    with TestClient(no_db_app(config, reg)) as client:
        return client.post("/v1/infer", json={"app_id": "support_bot", "text": text})


TEXT = (
    "Compare the trade-offs between a monolith and microservices for a small team, "
    "and explain step by step which one you would choose and why."
)
FREE_LARGE = "nvidia/nemotron-3-ultra-550b-a55b:free"


def test_text_routes_to_large_tier(config):
    from neuroroute.pipeline.estimator import rules_profile
    from neuroroute.pipeline.normalizer import Normalizer
    from neuroroute.pipeline.types import InferRequest

    req = Normalizer(config).normalize(InferRequest(app_id="support_bot", text=TEXT))
    assert rules_profile(req, config).complexity_score >= config.complexity_cutoffs.large


def test_api_groq_429_free_model_answers_trace_shows_fallback(config):
    large = config.tiers["large"]
    nim, cf = config.fallbacks["large"][:2]  # paid-tier fallbacks before the free one (D67)
    reg = fake_registry(
        config,
        {large: [RateLimited("429")], nim: [Timeout("slow")], cf: [ProviderError("down")],
         FREE_LARGE: ["Monolith first."]},
        default="Monolith first.",
    )  # fmt: skip
    r = _post(config, reg, TEXT)
    assert r.status_code == 200
    gen = next(s for s in r.json()["trace"]["steps"] if s["type"] == "generate")
    assert gen["model_id"] == FREE_LARGE and gen["error"] is None
    assert gen["cost_usd_est"] == 0  # free model, priced as itself
    tried = [(f["model_id"], f["reason"]) for f in gen["fallbacks"]]
    assert tried == [(large, "rate_limited"), (nim, "timeout"), (cf, "error")]


def test_api_free_model_answer_graded_by_a_paid_other_family_model(config):
    large = config.tiers["large"]
    reg = fake_registry(config, {large: [RateLimited("429")]}, default="Monolith first.")
    body = _post(config, reg, TEXT).json()
    check = next(s for s in body["trace"]["steps"] if s["type"] == "check")
    assert not config.model(check["model_id"]).fallback_only


def test_api_all_models_fail_node_error_and_controller_replans(config):
    large = config.tiers["large"]
    reg = fake_registry(
        config,
        {large: [RateLimited("429")], FREE_LARGE: [ProviderError("down")]}
        | {m: [ProviderError("down")] for m in config.fallbacks["large"]},
        default="Monolith first.",
    )
    r = _post(config, reg, TEXT)
    body = r.json()
    assert r.status_code == 200 and body["answer"] == "Monolith first."
    first_gen = next(
        s for s in body["trace"]["steps"] if s["type"] == "generate" and s["plan_index"] == 0
    )
    assert "all providers failed" in first_gen["error"]
    assert len(body["trace"]["plans"]) >= 2  # controller re-planned instead of failing


async def test_openrouter_client_sends_images_as_data_urls(config):
    from neuroroute.providers.base import Image

    sent = []

    def handler(req):
        sent.append(json.loads(req.content))
        body = {"choices": [{"message": {"content": "red"}}], "usage": {}}
        return httpx.Response(200, json=body)

    secrets = Secrets(_env_file=None, openrouter_api_key="k")
    reg = build_registry(config, secrets, transport=httpx.MockTransport(handler))
    r = await reg.model("nvidia/nemotron-3.5-super-vl:free").generate(
        [Message("system", "be brief"), Message("user", "colour?")],
        images=[Image(b"\x89PNG", "image/png")],
    )
    assert r.text == "red"
    system, user = sent[0]["messages"]
    assert system == {"role": "system", "content": "be brief"}
    assert user["content"][0] == {"type": "text", "text": "colour?"}
    assert user["content"][1]["image_url"]["url"] == "data:image/png;base64,iVBORw=="


# --- one time budget for the whole chain ------------------------------------------


class _Slow(FakeModelClient):
    """Takes `spend` seconds of (fake) clock, then replies from its script."""

    def __init__(self, clock, spend, script, provider):
        super().__init__("m", script, None, provider=provider)
        self.clock, self.spend, self.timeouts = clock, spend, []

    async def generate(self, messages, **kw):
        self.timeouts.append(kw["timeout"])
        self.clock.t += self.spend
        return await super().generate(messages, **kw)


async def test_next_provider_gets_only_the_time_left():
    clock = Clock()
    a = _Slow(clock, 20, [Timeout("slow")], "groq")
    b = _Slow(clock, 1, ["ok"], "openrouter")
    r = await FallbackClient([a, b], clock=clock).generate(HI, timeout=30)
    assert r.text == "ok"
    assert a.timeouts == [30] and b.timeouts == [pytest.approx(10)]


async def test_no_time_left_stops_with_timeout_and_skips_the_rest():
    clock = Clock()
    a = _Slow(clock, 30, [Timeout("slow")], "groq")
    b = _Slow(clock, 1, ["never"], "openrouter")
    with pytest.raises(Timeout, match="time budget"):
        await FallbackClient([a, b], clock=clock).generate(HI, timeout=30)
    assert b.calls == []


async def test_fast_429_leaves_almost_all_the_time_for_the_next():
    clock = Clock()
    a = _Slow(clock, 0.2, [RateLimited("429")], "groq")
    b = _Slow(clock, 1, ["ok"], "openrouter")
    await FallbackClient([a, b], clock=clock).generate(HI, timeout=30)
    assert b.timeouts == [pytest.approx(29.8)]
