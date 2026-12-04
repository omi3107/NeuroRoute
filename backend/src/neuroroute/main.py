"""FastAPI app factory.

`create_app()` builds a fresh app each call. Tests pass their own config and a
fake provider registry; the DB pool will be injected the same way (D25, D30).
"""

from fastapi import FastAPI

from neuroroute import __version__
from neuroroute.config import AppConfig, Secrets, load_config
from neuroroute.providers.registry import ProviderRegistry, build_registry


def create_app(
    config: AppConfig | None = None,
    registry: ProviderRegistry | None = None,
) -> FastAPI:
    config = config or load_config()  # bad config -> ConfigError -> app won't start
    registry = registry or build_registry(config, Secrets())
    app = FastAPI(title="NeuroRoute", version=__version__)
    app.state.config = config
    app.state.registry = registry

    @app.get("/health")
    def health() -> dict[str, str | bool]:
        return {"status": "ok", "version": __version__, "config_loaded": True}

    return app


# Module-level app for `uvicorn neuroroute.main:app`.
app = create_app()
