from fastapi.testclient import TestClient

from neuroroute import __version__
from neuroroute.db.pool import Database
from neuroroute.main import create_app
from tests.conftest import DOWN_DB_URL


def _health(config, registry, db):
    with TestClient(create_app(config, registry, db)) as client:  # `with` runs startup/shutdown
        return client.get("/health")


def test_health_with_db_up(config, registry, db_url):
    r = _health(config, registry, Database(db_url))
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": __version__, "config_loaded": True, "db": "ok"}


def test_health_with_db_down_still_answers(config, registry):
    r = _health(config, registry, Database(DOWN_DB_URL))
    assert r.status_code == 200
    assert r.json()["db"] == "down"
    assert r.json()["status"] == "ok"


def test_cors_allows_only_configured_origins(config, registry):
    from neuroroute.config import Secrets

    secrets = Secrets(_env_file=None, cors_origins="https://app.example.com")
    app = create_app(config, registry, Database(DOWN_DB_URL), secrets)
    with TestClient(app) as client:
        ok = client.get("/health", headers={"Origin": "https://app.example.com"})
        bad = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert ok.headers.get("access-control-allow-origin") == "https://app.example.com"
    assert "access-control-allow-origin" not in bad.headers
