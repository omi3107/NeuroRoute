"""FastAPI app factory.

`create_app()` builds a fresh app each call. Tests inject their own config,
fake provider registry and database (D25, D30, D31).
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from neuroroute import __version__
from neuroroute.api import router as infer_router
from neuroroute.config import AppConfig, Secrets, load_config
from neuroroute.db.pool import Database
from neuroroute.gateway import DbGate, Gate, NoStoreGate
from neuroroute.pipeline.pipeline import Pipeline
from neuroroute.providers.registry import ProviderRegistry, build_registry
from neuroroute.startup_check import warn_missing_keys


def create_app(
    config: AppConfig | None = None,
    registry: ProviderRegistry | None = None,
    db: Database | None = None,
    secrets: Secrets | None = None,
    gate: Gate | None = None,
) -> FastAPI:
    """`gate` checks API keys + rate limits (T-05.02). Default: Postgres-backed;
    tests pass `OpenGate()` to skip keys."""
    config = config or load_config()  # bad config -> ConfigError -> app won't start
    secrets = secrets or Secrets()
    if registry is None:
        warn_missing_keys(config, secrets)  # real clients only; fakes need no keys
        registry = build_registry(config, secrets)
    if db is None and secrets.database_url:
        db = Database(secrets.database_url.get_secret_value())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if db is not None:
            await db.open()  # DB down at startup is allowed; /health reports it
        yield
        if db is not None:
            await db.close()

    app = FastAPI(title="NeuroRoute", version=__version__, lifespan=lifespan)
    # Only our frontend (Vercel) and local dev may call the API from a browser.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=secrets.cors_origin_list(),
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )
    app.state.config = config
    app.state.registry = registry
    app.state.db = db
    app.state.gate = gate or (DbGate(db) if db is not None else NoStoreGate())
    app.state.pipeline = Pipeline(config, registry, db)
    app.include_router(infer_router)

    @app.get("/health")
    async def health() -> dict[str, str | bool]:
        db_ok = db is not None and await db.ping()
        return {
            "status": "ok",
            "version": __version__,
            "config_loaded": True,
            "db": "ok" if db_ok else "down",
        }

    return app


# Module-level app for `uvicorn neuroroute.main:app`.
app = create_app()
