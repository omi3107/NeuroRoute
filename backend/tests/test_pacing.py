"""Per-model requests-per-minute pacing (D65, user rule 6 Dec): every real API call
waits its turn so a model never gets more than ~90% of its published per-minute
limit. Run #1 sent 30-60 calls/min to OpenRouter (limit 20) and got 429s."""

import pytest

from neuroroute.config import Pacing, Secrets
from neuroroute.providers.base import Message, RateLimited
from neuroroute.providers.fakes import FakeModelClient
from neuroroute.providers.pacing import Paced, RpmLimiter, limit_key
from neuroroute.providers.registry import build_registry


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.slept.append(round(s, 3))
        self.t += s


def limiter(rpm, clock, max_wait=None):
    return RpmLimiter(rpm, clock=clock.now, sleep=clock.sleep, max_wait_s=max_wait)


async def test_calls_under_the_limit_never_wait():
    c = Clock()
    lim = limiter(3, c)
    for _ in range(3):
        await lim.acquire()
    assert c.slept == []


async def test_call_over_the_limit_waits_for_the_oldest_to_leave_the_window():
    c = Clock()
    lim = limiter(2, c)
    await lim.acquire()  # t=0
    c.t = 10
    await lim.acquire()  # t=10
    c.t = 20
    await lim.acquire()  # 3rd within 60 s: waits until t=60
    assert c.slept == [40.0] and c.t == 60
    await lim.acquire()  # next free slot when the t=10 call leaves: t=70
    assert c.slept == [40.0, 10.0]


async def test_never_more_than_rpm_in_any_60s_window():
    c = Clock()
    lim = limiter(5, c)
    stamps = []
    for _ in range(23):
        await lim.acquire()
        stamps.append(c.t)
    for i, t in enumerate(stamps):
        assert sum(1 for s in stamps if t <= s < t + 60) <= 5, i


async def test_wait_longer_than_max_wait_is_a_rate_limit_not_a_hang():
    """Live traffic: better to move on to a fallback model than to queue."""
    c = Clock()
    lim = limiter(1, c, max_wait=5)
    await lim.acquire()
    with pytest.raises(RateLimited, match="paced"):
        await lim.acquire()
    assert c.slept == []


def test_bad_rpm_rejected():
    with pytest.raises(ValueError):
        RpmLimiter(0)


@pytest.mark.parametrize(
    "provider,model,key",
    [
        ("openrouter", "nvidia/nemotron-3.5-lightning:free", "openrouter:free"),
        ("openrouter", "google/gemma-4-31b-it:free", "openrouter:free"),  # one shared bucket
        ("openrouter", "openai/gpt-4o", "openrouter:openai/gpt-4o"),
        ("groq", "openai/gpt-oss-120b", "groq:openai/gpt-oss-120b"),
        ("gemini", "gemini-3.5-flash-lite", "gemini:gemini-3.5-flash-lite"),
    ],
)
def test_limit_keys(provider, model, key):
    assert limit_key(provider, model) == key


def test_effective_rpm_keeps_headroom_below_the_published_limit():
    p = Pacing(headroom=0.9, max_wait_s=10, limits={"groq:x": 30, "openrouter:free": 20})
    assert p.effective_rpm("groq:x") == 27
    assert p.effective_rpm("openrouter:free") == 18
    assert p.effective_rpm("unknown") is None


async def test_paced_client_waits_then_calls_through():
    c = Clock()
    inner = FakeModelClient("m", script=["a", "b"])
    client = Paced(inner, limiter(1, c), methods=("generate",))
    assert client.model_id == "m" and client.provider == inner.provider
    await client.generate([Message("user", "x")])
    await client.generate([Message("user", "y")])
    assert c.slept == [60.0] and len(inner.calls) == 2


def test_every_real_client_in_the_registry_is_paced(config):
    reg = build_registry(config, Secrets(_env_file=None))
    for m in config.models:
        assert isinstance(reg.model(m.id), Paced) or _all_paced(reg.model(m.id)), m.id
    for part in (reg.embedder, reg.reranker, reg.web_search, reg.speech_to_text):
        assert isinstance(part, Paced), type(part)


def _all_paced(client) -> bool:
    chain = getattr(client, "_clients", None)
    return bool(chain) and all(isinstance(c, Paced) for c in chain)


def test_openrouter_free_models_share_one_limiter(config):
    reg = build_registry(config, Secrets(_env_file=None))
    free = [m.id for m in config.models if m.provider == "openrouter" and m.id.endswith(":free")]
    limiters = {id(_first(reg.model(mid)).limiter) for mid in free}
    assert len(free) > 1 and len(limiters) == 1


def test_config_has_a_limit_for_every_real_provider_key(config):
    keys = {limit_key(m.provider, m.id) for m in config.models}
    keys |= {f"gemini:{config.embedding.model}", f"cohere:{config.rag.reranker_model}",
             f"groq:{config.speech_to_text.model}", "tavily:search"}  # fmt: skip
    missing = sorted(k for k in keys if config.pacing.effective_rpm(k) is None)
    assert missing == []


def _first(client):
    if isinstance(client, Paced):
        return client
    chain = getattr(client, "_clients", None)
    return chain[0]


async def test_waits_are_counted_for_the_current_request():
    from neuroroute.providers.pacing import track_waits, waited_s

    c = Clock()
    lim = limiter(1, c)
    track_waits()
    await lim.acquire()
    await lim.acquire()  # queued 60 s
    assert waited_s() == 60.0
    track_waits()  # next request starts at zero
    assert waited_s() == 0.0


def test_pipeline_leaves_pacing_queue_out_of_latency_when_configured(config, registry):
    import time

    from neuroroute.pipeline.pipeline import Pipeline
    from neuroroute.providers.pacing import _WAITS

    start = time.perf_counter() - 5.0  # 5 s ago
    _WAITS.set([4.0])  # 4 of them queued for a slot
    live = Pipeline(config, registry, None)
    assert live._elapsed_ms(start) >= 5000  # live traffic: the wait is real latency
    off = config.model_copy(
        update={"pacing": config.pacing.model_copy(update={"count_wait_in_latency": False})}
    )
    assert 1000 <= Pipeline(off, registry, None)._elapsed_ms(start) < 1500
