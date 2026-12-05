"""Admin CLI for app API keys (T-05.02). Run from backend/ (uses DATABASE_URL):

    uv run python -m neuroroute.admin create <app_id> [--label demo]
    uv run python -m neuroroute.admin revoke <key_id>
    uv run python -m neuroroute.admin list

`create` prints the new key ONCE; only its SHA-256 hash is stored.
"""

import argparse
import asyncio
import sys
import uuid

import asyncpg

from neuroroute.config import AppConfig, Secrets, load_config
from neuroroute.gateway import hash_key, new_key


class AdminError(Exception):
    """Bad admin input (unknown app, unknown key id)."""


async def create_key(
    conn: asyncpg.Connection, config: AppConfig, app_id: str, label: str | None = None
) -> tuple[str, str]:
    """New active key for `app_id`. Returns (key_id, key); the key is not stored."""
    if app_id not in config.apps:
        raise AdminError(f"unknown app_id '{app_id}' (known: {', '.join(sorted(config.apps))})")
    key = new_key()
    key_id = await conn.fetchval(
        "INSERT INTO api_keys (app_id, key_hash, label) VALUES ($1, $2, $3) RETURNING id",
        app_id,
        hash_key(key),
        label,
    )
    return str(key_id), key


async def revoke_key(conn: asyncpg.Connection, key_id: str) -> None:
    """Deactivate a key (kept for the record). Unknown or already-revoked id -> AdminError."""
    try:
        uid = uuid.UUID(key_id)
    except ValueError:
        raise AdminError(f"not a key id: '{key_id}'") from None
    done = await conn.fetchval(
        "UPDATE api_keys SET active = false, revoked_at = now()"
        " WHERE id = $1 AND active RETURNING id",
        uid,
    )
    if done is None:
        raise AdminError(f"no active key with id {key_id}")


async def list_keys(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    return await conn.fetch(
        "SELECT id, app_id, label, active, created_at, revoked_at FROM api_keys ORDER BY created_at"
    )


async def _main(args: argparse.Namespace) -> int:
    url = Secrets().database_url
    if url is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    conn = await asyncpg.connect(url.get_secret_value())
    try:
        if args.cmd == "create":
            key_id, key = await create_key(conn, load_config(), args.app_id, args.label)
            print(f"key id: {key_id}\napp:    {args.app_id}\nkey:    {key}")
            print("Save the key now: it is not stored and can't be shown again.")
        elif args.cmd == "revoke":
            await revoke_key(conn, args.key_id)
            print(f"revoked {args.key_id}")
        else:
            for r in await list_keys(conn):
                state = "active" if r["active"] else f"revoked {r['revoked_at']:%Y-%m-%d}"
                print(f"{r['id']}  {r['app_id']:<16} {state:<18} {r['label'] or ''}")
    except AdminError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        await conn.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="neuroroute.admin", description="Manage app API keys")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create a key for an app (printed once)")
    c.add_argument("app_id")
    c.add_argument("--label")
    r = sub.add_parser("revoke", help="revoke a key by id")
    r.add_argument("key_id")
    sub.add_parser("list", help="list keys (never shows the keys themselves)")
    return asyncio.run(_main(p.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
