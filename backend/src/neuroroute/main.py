"""FastAPI app factory.

`create_app()` builds a fresh app each call. Later tickets add parameters
(config, provider registry, DB pool) so tests can inject fakes (D25, D30).
"""

from fastapi import FastAPI

from neuroroute import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="NeuroRoute", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


# Module-level app for `uvicorn neuroroute.main:app`.
app = create_app()
