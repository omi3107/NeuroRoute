"""Per-app API keys + rate limits (T-05.02): real DbGate on the Docker DB (D31),
fake models (D25)."""

import asyncio

import asyncpg
import pytest
from fastapi.testclient import TestClient

from neuroroute.admin import AdminError, create_key, list_keys, main, revoke_key
from neuroroute.config import Secrets
from neuroroute.db.pool import Database
from neuroroute.gateway import hash_key
from neuroroute.main import create_app
from neuroroute.providers.registry import fake_registry
from tests.conftest import DOWN_DB_URL, no_db_app

Q = {"text": "Capital of France?"}


def _run(url, fn, *args):
    async def go():
        conn = await asyncpg.connect(url)
        try:
            return await fn(conn, *args)
        finally:
            await conn.close()

    return asyncio.run(go())


async def _reset(conn):
    await conn.execute("DELETE FROM api_keys; DELETE FROM rate_limits")


@pytest.fixture
def keys(config, db_url):
    """Fresh tables + one active key per app: {app_id: key}."""
    _run(db_url, _reset)
    return {a: _run(db_url, create_key, config, a, "test")[1] for a in config.apps}


def _app(config, db_url, reg=None):
    reg = reg or fake_registry(config)
    return create_app(config, reg, Database(db_url), Secrets(_env_file=None))


def _post(app, body=Q, headers=None, path="/v1/infer"):
    with TestClient(app) as client:
        return client.post(path, json=body, headers=headers or {})


def _bearer(key):
    return {"Authorization": f"Bearer {key}"}


# --- 401 / 403 -------------------------------------------------------------------


def test_no_key_is_401(config, db_url, keys):
    r = _post(_app(config, db_url))
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"
    assert "missing API key" in r.json()["detail"]


@pytest.mark.parametrize("path", ["/v1/infer", "/v1/infer/stream"])
def test_valid_bearer_key_answers_as_its_app(config, db_url, keys, path):
    r = _post(_app(config, db_url), headers=_bearer(keys["support_bot"]), path=path)
    assert r.status_code == 200
    assert "support_bot" in r.text  # trace.app / stream `app` event


def test_x_api_key_header_also_works(config, db_url, keys):
    r = _post(_app(config, db_url), headers={"X-API-Key": keys["ar_assistant"]})
    assert r.status_code == 200
    assert r.json()["trace"]["app"]["app_id"] == "ar_assistant"


def test_key_decides_app_when_body_has_none(config, db_url, keys):
    r = _post(_app(config, db_url), headers=_bearer(keys["venturexr_tutor"]))
    assert r.json()["trace"]["app"]["app_id"] == "venturexr_tutor"


def test_matching_body_app_id_is_fine(config, db_url, keys):
    body = {**Q, "app_id": "support_bot"}
    r = _post(_app(config, db_url), body, _bearer(keys["support_bot"]))
    assert r.status_code == 200


def test_body_app_id_for_another_app_is_403(config, db_url, keys):
    reg = fake_registry(config)
    body = {**Q, "app_id": "venturexr_tutor"}
    r = _post(_app(config, db_url, reg), body, _bearer(keys["support_bot"]))
    assert r.status_code == 403
    assert all(not reg.model(m.id).calls for m in config.models)


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": "Bearer nr_not-a-real-key"},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer " + "x" * 5000},
        {"X-API-Key": "nr_wrong"},
    ],
)
def test_bad_key_or_header_is_401(config, db_url, keys, headers):
    r = _post(_app(config, db_url), headers=headers)
    assert r.status_code == 401


def test_revoked_key_is_401(config, db_url, keys):
    key_id = _run(
        db_url,
        lambda c: c.fetchval(
            "SELECT id::text FROM api_keys WHERE key_hash = $1", hash_key(keys["support_bot"])
        ),
    )
    _run(db_url, revoke_key, key_id)
    r = _post(_app(config, db_url), headers=_bearer(keys["support_bot"]))
    assert r.status_code == 401
    # other apps' keys still work
    assert _post(_app(config, db_url), headers=_bearer(keys["ar_assistant"])).status_code == 200


def test_key_for_app_no_longer_in_config_is_401(config, db_url, keys):
    apps = {k: v for k, v in config.apps.items() if k != "support_bot"}
    cfg = config.model_copy(update={"apps": apps})
    r = _post(_app(cfg, db_url), headers=_bearer(keys["support_bot"]))
    assert r.status_code == 401


def test_no_database_configured_is_503(config, registry):
    from neuroroute.main import create_app as real_create_app

    app = real_create_app(config, registry, None, Secrets(_env_file=None))
    r = _post(app, headers=_bearer("nr_anything"))
    assert r.status_code == 503


def test_database_down_is_503(config, registry):
    app = create_app(config, registry, Database(DOWN_DB_URL), Secrets(_env_file=None))
    assert _post(app, headers=_bearer("nr_anything")).status_code == 503


def test_health_needs_no_key(config, db_url):
    with TestClient(_app(config, db_url)) as client:
        assert client.get("/health").status_code == 200


# --- 429 -------------------------------------------------------------------------


def _limited(config, app_id, n):
    app = config.apps[app_id].model_copy(update={"rate_limit_per_min": n})
    return config.model_copy(update={"apps": {**config.apps, app_id: app}})


def test_over_limit_is_429_with_retry_after(config, db_url, keys):
    cfg = _limited(config, "support_bot", 2)
    reg = fake_registry(cfg)
    with TestClient(_app(cfg, db_url, reg)) as client:
        codes = [
            client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"])) for _ in range(3)
        ]
    assert [r.status_code for r in codes] == [200, 200, 429]
    retry = int(codes[2].headers["Retry-After"])
    assert 1 <= retry <= 60
    assert "2 requests/min" in codes[2].json()["detail"]


def test_one_app_over_limit_does_not_block_others(config, db_url, keys):
    cfg = _limited(config, "support_bot", 1)
    with TestClient(_app(cfg, db_url)) as client:
        client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"]))
        blocked = client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"]))
        other = client.post("/v1/infer", json=Q, headers=_bearer(keys["ar_assistant"]))
    assert blocked.status_code == 429
    assert other.status_code == 200


def test_429_calls_no_model(config, db_url, keys):
    cfg = _limited(config, "support_bot", 1)
    with TestClient(_app(cfg, db_url)) as client:
        client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"]))
    reg = fake_registry(cfg)
    r = _post(_app(cfg, db_url, reg), headers=_bearer(keys["support_bot"]))
    assert r.status_code == 429
    assert all(not reg.model(m.id).calls for m in cfg.models)


def test_bad_key_does_not_use_up_the_limit(config, db_url, keys):
    cfg = _limited(config, "support_bot", 1)
    with TestClient(_app(cfg, db_url)) as client:
        for _ in range(3):
            client.post("/v1/infer", json=Q, headers=_bearer("nr_wrong"))
        ok = client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"]))
    assert ok.status_code == 200


def test_counter_is_one_row_per_app_per_minute(config, db_url, keys):
    with TestClient(_app(config, db_url)) as client:
        for _ in range(3):
            client.post("/v1/infer", json=Q, headers=_bearer(keys["support_bot"]))
    rows = _run(
        db_url, lambda c: c.fetch("SELECT count FROM rate_limits WHERE app_id = $1", "support_bot")
    )
    assert sum(r["count"] for r in rows) == 3 and len(rows) <= 2  # <=2: minute may roll over


# --- open gate (tests / explicit local runs) ---------------------------------------


def test_open_gate_still_needs_app_id(config, registry):
    r = _post(no_db_app(config, registry), Q)
    assert r.status_code == 422


# --- admin CLI ----------------------------------------------------------------------


def test_admin_stores_only_the_hash(config, db_url):
    _run(db_url, _reset)
    key_id, key = _run(db_url, create_key, config, "support_bot", "demo")
    assert key.startswith("nr_") and len(key) > 40
    stored = _run(
        db_url, lambda c: c.fetchrow("SELECT * FROM api_keys WHERE id::text = $1", key_id)
    )
    assert stored["key_hash"] == hash_key(key) and key not in str(dict(stored))
    assert all(key not in str(dict(r)) for r in _run(db_url, list_keys))


def test_admin_keys_are_unique(config, db_url):
    a = _run(db_url, create_key, config, "support_bot", None)[1]
    b = _run(db_url, create_key, config, "support_bot", None)[1]
    assert a != b


def test_admin_unknown_app_refused(config, db_url):
    with pytest.raises(AdminError, match="unknown app_id"):
        _run(db_url, create_key, config, "nope", None)


@pytest.mark.parametrize("key_id", ["not-a-uuid", "00000000-0000-0000-0000-000000000000"])
def test_admin_revoke_unknown_id_refused(db_url, key_id):
    with pytest.raises(AdminError):
        _run(db_url, revoke_key, key_id)


def test_admin_revoke_twice_refused(config, db_url):
    key_id, _ = _run(db_url, create_key, config, "support_bot", None)
    _run(db_url, revoke_key, key_id)
    with pytest.raises(AdminError, match="no active key"):
        _run(db_url, revoke_key, key_id)


def test_admin_cli_create_prints_key_once(config, db_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert main(["create", "ar_assistant", "--label", "cli"]) == 0
    out = capsys.readouterr().out
    key = next(line.split()[-1] for line in out.splitlines() if line.startswith("key:"))
    assert (
        _run(
            db_url,
            lambda c: c.fetchval("SELECT app_id FROM api_keys WHERE key_hash = $1", hash_key(key)),
        )
        == "ar_assistant"
    )
    assert main(["list"]) == 0
    assert key not in capsys.readouterr().out


def test_admin_cli_bad_app_exits_1(db_url, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", db_url)
    assert main(["create", "nope"]) == 1
    assert "unknown app_id" in capsys.readouterr().err


def test_old_windows_are_deleted(config, db_url, keys):
    async def seed(c):
        await c.execute(
            "INSERT INTO rate_limits (app_id, window_start, count) VALUES"
            " ('support_bot', date_trunc('minute', now()) - interval '5 minutes', 9),"
            " ('ar_assistant', date_trunc('minute', now()) - interval '5 minutes', 9)"
        )

    _run(db_url, seed)
    _post(_app(config, db_url), headers=_bearer(keys["support_bot"]))
    rows = _run(db_url, lambda c: c.fetch("SELECT app_id, count FROM rate_limits"))
    # support_bot's old window is gone (only the current one is ever needed);
    # other apps clean their own rows on their next call
    assert [r["count"] for r in rows if r["app_id"] == "support_bot"] == [1]
