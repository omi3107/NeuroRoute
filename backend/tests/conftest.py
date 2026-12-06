import asyncio
import os
import uuid
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from neuroroute.config import AppConfig, Secrets, load_config
from neuroroute.db.migrate import migrate
from neuroroute.providers.registry import ProviderRegistry, fake_registry

# Local Docker DB from docker-compose.yml (D31). Override with TEST_DATABASE_URL.
DEFAULT_TEST_DB = "postgresql://neuroroute:neuroroute@localhost:5433/neuroroute"
# Nothing listens on port 1, so this is a DB that is always "down".
DOWN_DB_URL = "postgresql://nobody:nothing@127.0.0.1:1/none"


@pytest.fixture
def config() -> AppConfig:
    """The real config, with the semantic cache off: tests share one DB, so a
    repeat question would be answered from another test's cache entry.
    Cache tests turn it back on (tests/test_semantic_cache.py).
    Helper calls go to the small tier here (helper_model=None), as the fakes
    were scripted before D60; tests/test_helper_model.py checks the real split.
    Apps have no knowledge base here (no KB lookup node in plans, D64);
    tests/test_kb_lookup.py turns it on.
    The fine-tuned classifier is off: a model exported into backend/models/ on
    this machine must not change other tests (tests/test_classifier.py uses fakes)."""
    cfg = load_config()
    no_kb = {k: a.model_copy(update={"knowledge_base": False}) for k, a in cfg.apps.items()}
    return cfg.model_copy(
        update={
            "cache": cfg.cache.model_copy(update={"enabled": False}),
            "helper_model": None,
            "apps": no_kb,
            "estimator": cfg.estimator.model_copy(update={"classifier": None}),
        }
    )


@pytest.fixture
def registry(config) -> ProviderRegistry:
    return fake_registry(config)


def _with_db(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


@pytest.fixture(scope="session")
def db_url() -> str:
    """A throwaway database for this test session, with all migrations applied.
    Dropped at the end. Skips DB tests if the Docker DB isn't running."""
    admin_url = os.environ.get("TEST_DATABASE_URL") or DEFAULT_TEST_DB
    name = f"neuroroute_test_{uuid.uuid4().hex[:8]}"

    async def admin(sql: str) -> None:
        conn = await asyncpg.connect(admin_url, timeout=3)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        asyncio.run(admin(f'CREATE DATABASE "{name}"'))
    except Exception as e:  # noqa: BLE001 - any failure means "no test DB"
        pytest.skip(f"test DB not reachable ({type(e).__name__}); run: docker compose up -d db")
    url = _with_db(admin_url, name)
    asyncio.run(migrate(url, load_config().embedding.dim))
    yield url
    asyncio.run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def no_fallbacks(config: AppConfig) -> AppConfig:
    """Config without fallback models: for tests about what happens when a model fails."""
    return config.model_copy(update={"fallbacks": {}})


def no_db_app(config: AppConfig, registry: ProviderRegistry, secrets: Secrets | None = None):
    """App with no database at all. Blank Secrets, so .env (and Neon) are never read.
    Faster than a "DB down" address, which costs ~2 s per connect try on Windows."""
    from neuroroute.gateway import OpenGate
    from neuroroute.main import create_app

    return create_app(config, registry, None, secrets or Secrets(_env_file=None), gate=OpenGate())


def open_app(config: AppConfig, registry: ProviderRegistry, db=None):
    """App with a database but no API-key check (tests about the pipeline, not keys)."""
    from neuroroute.gateway import OpenGate
    from neuroroute.main import create_app

    return create_app(config, registry, db, Secrets(_env_file=None), gate=OpenGate())


@pytest.fixture(autouse=True)
def _no_real_tavily(monkeypatch):
    """Tavily is never called for real in pytest (D25): only through httpx.MockTransport."""
    from neuroroute.providers.http_clients import TavilyClient

    real_search = TavilyClient.search

    async def guarded(self, *args, **kwargs):
        if self._transport is None:
            pytest.fail("real Tavily call in a test: use FakeWebSearch or MockTransport")
        return await real_search(self, *args, **kwargs)

    monkeypatch.setattr(TavilyClient, "search", guarded)


@pytest.fixture(autouse=True)
def _no_real_cohere(monkeypatch):
    """Cohere Rerank is never called for real in pytest (D25): trial quota is 1,000/month."""
    from neuroroute.providers.http_clients import CohereReranker

    real_rerank = CohereReranker.rerank

    async def guarded(self, *args, **kwargs):
        if self._transport is None:
            pytest.fail("real Cohere call in a test: use FakeReranker or MockTransport")
        return await real_rerank(self, *args, **kwargs)

    monkeypatch.setattr(CohereReranker, "rerank", guarded)


@pytest.fixture(autouse=True)
def _no_real_embeddings(monkeypatch):
    """Gemini embeddings are never called for real in pytest (D25)."""
    from neuroroute.providers.http_clients import GeminiEmbedder

    real_embed = GeminiEmbedder._embed

    async def guarded(self, *args, **kwargs):
        if self._transport is None:
            pytest.fail("real Gemini embedding call in a test: use FakeEmbedder or MockTransport")
        return await real_embed(self, *args, **kwargs)

    monkeypatch.setattr(GeminiEmbedder, "_embed", guarded)
