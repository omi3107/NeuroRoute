"""Who is calling, and may they call now? (T-05.02, SPEC-05)

- API keys: `Authorization: Bearer <key>` or `X-API-Key: <key>`. Only the SHA-256
  hash is stored (table `api_keys`). The key decides the app; a body `app_id`
  that names another app is refused (403), so a key can't act as another app.
- Rate limit: fixed one-minute window per app, one upsert-increment SQL
  statement on `rate_limits`; over `rate_limit_per_min` -> 429 + Retry-After.

`Gate` is the seam: `DbGate` in production, `OpenGate` (trusts the body
`app_id`, no limit) only for tests and local runs that pass it on purpose.
"""

import hashlib
import math
import secrets
from typing import Protocol

from fastapi import HTTPException, Request

from neuroroute.config import AppConfig
from neuroroute.db.pool import Database

KEY_PREFIX = "nr_"
_MAX_KEY_LEN = 200  # real keys are ~46 chars; refuse junk before hashing


def new_key() -> str:
    """A fresh random key (shown once, never stored)."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class GateUnavailable(Exception):
    """The key / rate-limit store can't be reached (-> 503)."""


class Gate(Protocol):
    async def app_for_key(self, key: str) -> str | None:
        """The app this active key belongs to, or None (unknown / revoked)."""
        ...

    async def hit(self, app_id: str, limit: int) -> float | None:
        """Count one call. None = allowed; else seconds until the window resets."""
        ...


class DbGate:
    def __init__(self, db: Database):
        self._db = db

    async def _pool(self):
        if self._db.pool is None:
            await self._db.open()
        if self._db.pool is None:
            raise GateUnavailable("database down")
        return self._db.pool

    async def app_for_key(self, key: str) -> str | None:
        try:
            pool = await self._pool()
            return await pool.fetchval(
                "SELECT app_id FROM api_keys WHERE key_hash = $1 AND active", hash_key(key)
            )
        except GateUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - any DB failure = can't check keys
            raise GateUnavailable(type(e).__name__) from e

    async def hit(self, app_id: str, limit: int) -> float | None:
        try:
            pool = await self._pool()
            row = await pool.fetchrow(
                # Old windows are never read again: the same statement deletes them.
                """WITH old AS (
                     DELETE FROM rate_limits
                     WHERE app_id = $1 AND window_start < date_trunc('minute', now()))
                   INSERT INTO rate_limits (app_id, window_start, count)
                   VALUES ($1, date_trunc('minute', now()), 1)
                   ON CONFLICT (app_id, window_start)
                   DO UPDATE SET count = rate_limits.count + 1
                   RETURNING count,
                     EXTRACT(EPOCH FROM window_start + interval '1 minute' - now())
                       AS left_s""",
                app_id,
            )
        except GateUnavailable:
            raise
        except Exception as e:  # noqa: BLE001
            raise GateUnavailable(type(e).__name__) from e
        if row["count"] <= limit:
            return None
        return max(float(row["left_s"]), 0.0)


class NoStoreGate:
    """No database configured: keys can't be checked, so every call is refused (503)."""

    async def app_for_key(self, key: str) -> str | None:
        raise GateUnavailable("no database configured")

    async def hit(self, app_id: str, limit: int) -> float | None:
        raise GateUnavailable("no database configured")


class OpenGate:
    """No keys, no limits. Tests and explicit local runs only."""

    async def app_for_key(self, key: str) -> str | None:
        return None

    async def hit(self, app_id: str, limit: int) -> float | None:
        return None


def _key_from(request: Request) -> str | None:
    auth = request.headers.get("authorization")
    if auth is not None:
        scheme, _, value = auth.strip().partition(" ")
        if scheme.lower() != "bearer" or not value.strip():
            raise _unauthorized("Authorization header must be 'Bearer <key>'")
        return value.strip()
    key = request.headers.get("x-api-key")
    return key.strip() if key is not None and key.strip() else None


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def resolve_app(request: Request, body_app_id: str | None) -> str:
    """The calling app's id, after key check + rate limit. Raises HTTPException."""
    gate: Gate = request.app.state.gate
    config: AppConfig = request.app.state.config
    if isinstance(gate, OpenGate):
        if not body_app_id:
            raise HTTPException(422, detail="app_id is required")
        return body_app_id  # unknown ids are refused by the pipeline (422)

    key = _key_from(request)
    if key is None:
        raise _unauthorized("missing API key (Authorization: Bearer <key> or X-API-Key)")
    if len(key) > _MAX_KEY_LEN:
        raise _unauthorized("invalid or revoked API key")
    try:
        app_id = await gate.app_for_key(key)
    except GateUnavailable:
        raise HTTPException(503, detail="key check unavailable, try again shortly") from None
    if app_id is None or app_id not in config.apps:  # revoked, unknown, or app removed
        raise _unauthorized("invalid or revoked API key")
    if body_app_id and body_app_id != app_id:
        raise HTTPException(403, detail=f"this key belongs to app '{app_id}', not '{body_app_id}'")

    try:
        wait_s = await gate.hit(app_id, config.apps[app_id].rate_limit_per_min)
    except GateUnavailable:
        raise HTTPException(503, detail="rate limiter unavailable, try again shortly") from None
    if wait_s is not None:
        retry = max(1, math.ceil(wait_s))
        raise HTTPException(
            429,
            detail=f"rate limit: {config.apps[app_id].rate_limit_per_min} requests/min "
            f"for '{app_id}'; retry in {retry} s",
            headers={"Retry-After": str(retry)},
        )
    return app_id
