"""FastAPI app factory.

`create_app()` builds a fresh app each call. Tests pass their own config;
later tickets add the provider registry and DB pool the same way (D25, D30).
"""

from fastapi import FastAPI

from neuroroute import __version__
from neuroroute.config import AppConfig, load_config


def create_app(config: AppConfig | None = None) -> FastAPI:
    config = config or load_config()  # bad config -> ConfigError -> app won't start
    app = FastAPI(title="NeuroRoute", version=__version__)
    app.state.config = config

    @app.get("/health")
    def health() -> dict[str, str | bool]:
        return {"status": "ok", "version": __version__, "config_loaded": True}

    return app


# Module-level app for `uvicorn neuroroute.main:app`.
app = create_app()
