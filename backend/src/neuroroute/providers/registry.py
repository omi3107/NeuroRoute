"""Provider registry: the single place that creates provider clients (D30).

The app builds it from config + secrets (`build_registry`); tests build it from
fakes (`fake_registry`). Everything else asks the registry by role.
"""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime

import httpx

from neuroroute.config import AppConfig, Secrets, Tier
from neuroroute.providers.base import (
    Embedder,
    ModelClient,
    Reranker,
    SpeechToText,
    WebSearch,
)
from neuroroute.providers.fakes import (
    FakeEmbedder,
    FakeModelClient,
    FakeReranker,
    FakeSpeechToText,
    FakeWebSearch,
    ScriptItem,
)
from neuroroute.providers.fallback import FallbackClient
from neuroroute.providers.http_clients import (
    CloudflareClient,
    CohereReranker,
    GeminiClient,
    GeminiEmbedder,
    GroqClient,
    GroqWhisper,
    NimClient,
    OpenRouterClient,
    TavilyClient,
)
from neuroroute.providers.pacing import Paced, RpmLimiter, TokenLimiter, limit_key
from neuroroute.rag.rerank import LocalOnnxReranker

Now = Callable[[], datetime]


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ProviderRegistry:
    def __init__(
        self,
        config: AppConfig,
        models: Mapping[str, ModelClient],
        *,
        embedder: Embedder | None = None,
        reranker: Reranker | None = None,
        local_reranker: Reranker | None = None,
        web_search: WebSearch | None = None,
        speech_to_text: SpeechToText | None = None,
        now: Now | None = None,
    ):
        self._config = config
        self._models = dict(models)
        self._chains: dict[tuple[str, ...], ModelClient] = {}
        self.embedder = embedder
        self.reranker = reranker  # main: Cohere Rerank (D40)
        self.local_reranker = local_reranker  # fallback: local ONNX MiniLM
        self.web_search = web_search
        self.speech_to_text = speech_to_text
        # The clock tool's time source: real UTC time; tests freeze it here (D30).
        self.now: Now = now or _utc_now

    def model(self, model_id: str) -> ModelClient:
        try:
            return self._models[model_id]
        except KeyError:
            raise KeyError(f"no client for model '{model_id}'") from None

    def chain(self, model_id: str, role: str) -> ModelClient:
        """`model_id`, then the `fallbacks.<role>` models, as one client (T-05.04).
        Cached per chain, so the 429 cool-down is shared across requests."""
        ids = [model_id] + [
            m for m in self._config.fallbacks.get(role, []) if m != model_id and m in self._models
        ]
        if len(ids) == 1:
            return self.model(model_id)
        key = tuple(ids)
        if key not in self._chains:
            self._chains[key] = fallback_client(self._config, [self._models[i] for i in ids])
        return self._chains[key]

    def for_tier(self, tier: Tier) -> ModelClient:
        return self.model(self._config.tiers[tier])

    def for_skill(self, skill: str) -> ModelClient:
        """First configured model with this skill (e.g. 'vision'); never a
        fallback-only model."""
        for m in self._config.models:
            if m.skill == skill and not m.fallback_only and m.id in self._models:
                return self._models[m.id]
        raise KeyError(f"no client with skill '{skill}'")


def with_backups(config: AppConfig, model_id: str, chain: list[ModelClient]) -> ModelClient:
    """One client, or a FallbackClient over the model's provider chain (T-05.04)."""
    if len(chain) == 1:
        return chain[0]
    return fallback_client(config, chain, report_as=model_id)


def fallback_client(
    config: AppConfig, chain: list[ModelClient], report_as: str | None = None
) -> FallbackClient:
    """The one place config knobs reach a FallbackClient (cool-down, attempt cap)."""
    return FallbackClient(
        chain,
        cooldown_s=config.provider_cooldown_s,
        report_as=report_as,
        attempt_s=config.fallback_attempt_s,
    )


def _key(secret) -> str | None:
    return secret.get_secret_value() if secret else None


def build_registry(
    config: AppConfig,
    secrets: Secrets,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ProviderRegistry:
    """Real clients for every model in config. A missing key is not an error
    here (so the app can start without every key); that client fails with
    ProviderError when called."""
    makers: dict[str, Callable[[str], ModelClient]] = {
        "gemini": lambda mid: GeminiClient(
            mid,
            _key(secrets.gemini_api_key),
            transport=transport,
            thinking_level=config.model(mid).thinking_level,
        ),
        "groq": lambda mid: GroqClient(mid, _key(secrets.groq_api_key), transport=transport),
        "openrouter": lambda mid: OpenRouterClient(
            mid, _key(secrets.openrouter_api_key), transport=transport
        ),
        "nvidia_nim": lambda mid: NimClient(
            mid,
            _key(secrets.nvidia_api_key),
            transport=transport,
            thinking=config.model(mid).thinking,
        ),
        "cloudflare": lambda mid: CloudflareClient(
            mid,
            _key(secrets.cloudflare_api_token),
            account_id=_key(secrets.cloudflare_account_id),
            transport=transport,
        ),
    }
    limiters: dict[str, RpmLimiter] = {}
    token_limiters: dict[str, TokenLimiter] = {}

    def pace(client, provider: str, model_id: str, methods: tuple[str, ...]):
        """Every real call takes a per-minute slot first (D65). One limiter per
        limit key, shared by every client that counts against it."""
        key = limit_key(provider, model_id)
        rpm = config.pacing.effective_rpm(key)
        if rpm is None:
            raise ValueError(f"pacing: no per-minute limit in config for '{key}'")
        if key not in limiters:
            limiters[key] = RpmLimiter(rpm, max_wait_s=config.pacing.max_wait_s, name=key)
        tpm = config.pacing.effective_tpm(key)
        if tpm is not None and key not in token_limiters:
            token_limiters[key] = TokenLimiter(
                tpm,
                config.pacing.effective_tpd(key),
                max_wait_s=config.pacing.max_wait_s,
                name=key,
            )
        return Paced(client, limiters[key], methods, tokens=token_limiters.get(key))

    def model(provider: str, mid: str) -> ModelClient:
        return pace(makers[provider](mid), provider, mid, ("generate",))

    clients: dict[str, ModelClient] = {}
    for m in config.models:
        chain = [model(m.provider, m.id)] + [model(b.provider, b.id) for b in m.backups]
        clients[m.id] = with_backups(config, m.id, chain)
    web_search = TavilyClient(
        _key(secrets.tavily_api_key), timeout=config.tools.web_search_timeout_s, transport=transport
    )
    embedder = GeminiEmbedder(
        config.embedding.model,
        _key(secrets.gemini_api_key),
        dim=config.embedding.dim,
        transport=transport,
    )
    reranker = CohereReranker(
        config.rag.reranker_model,
        _key(secrets.cohere_api_key),
        timeout=config.rag.reranker_timeout_s,
        transport=transport,
    )
    stt = GroqWhisper(config.speech_to_text.model, _key(secrets.groq_api_key), transport=transport)
    return ProviderRegistry(
        config,
        clients,
        embedder=pace(embedder, "gemini", config.embedding.model,
                      ("embed_documents", "embed_query")),
        reranker=pace(reranker, "cohere", config.rag.reranker_model, ("rerank",)),
        local_reranker=LocalOnnxReranker(),  # on this machine: no quota
        web_search=pace(web_search, "tavily", "search", ("search",)),
        speech_to_text=pace(stt, "groq", config.speech_to_text.model, ("transcribe",)),
    )  # fmt: skip


def fake_registry(
    config: AppConfig,
    scripts: Mapping[str, list[ScriptItem]] | None = None,
    *,
    default: ScriptItem | None = "ok",
    web_search: FakeWebSearch | None = None,
    embedder: FakeEmbedder | None = None,
    reranker: FakeReranker | None = None,
    local_reranker: FakeReranker | None = None,
    speech_to_text: FakeSpeechToText | None = None,
    now: Now | None = None,
    backups: bool = False,
) -> ProviderRegistry:
    """A FakeModelClient for every model in config. With `backups=True`, models
    with backup providers get a FallbackClient over fakes (scripts key
    "<provider>:<id>" for a backup), like production (T-05.04); by default each
    model is one plain fake, so tests can read its `.calls`. `scripts` maps model id
    to its scripted replies; unscripted calls answer `default`. Web search is
    always a fake (no hits unless scripted): tests never reach Tavily (D25).
    Embeddings are a FakeEmbedder (hashed bag of words) and both re-rankers are
    FakeRerankers (shared-word scores) unless passed."""
    scripts = scripts or {}
    clients = {
        m.id: with_backups(
            config,
            m.id,
            [
                FakeModelClient(
                    m.id, scripts.get(m.id), default, provider=m.provider if backups else "fake"
                )
            ]
            + [
                FakeModelClient(
                    b.id, scripts.get(f"{b.provider}:{b.id}"), default, provider=b.provider
                )
                for b in (m.backups if backups else [])
            ],
        )
        for m in config.models
    }
    return ProviderRegistry(
        config,
        clients,
        embedder=embedder or FakeEmbedder(config.embedding.model, config.embedding.dim),
        reranker=reranker or FakeReranker(),
        local_reranker=local_reranker or FakeReranker(),
        web_search=web_search or FakeWebSearch(),
        speech_to_text=speech_to_text or FakeSpeechToText(model_id=config.speech_to_text.model),
        now=now,
    )
