"""Tiny migration runner: applies `migrations/NNN_*.sql` in order, once each.

Applied versions are recorded in `schema_migrations`, so re-running is a no-op.
Each file runs in its own transaction. Run from backend/:
    uv run python -m neuroroute.db.migrate            (uses DATABASE_URL)
"""

import asyncio
from pathlib import Path

import asyncpg

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _render(sql: str, embedding_dim: int) -> str:
    return sql.replace("{{EMBEDDING_DIM}}", str(embedding_dim))


async def migrate(dsn: str, embedding_dim: int) -> list[str]:
    """Apply pending migrations. Returns the versions applied this run."""
    applied_now: list[str] = []
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {r["version"] for r in await conn.fetch("SELECT version FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = path.stem
            if version in done:
                continue
            async with conn.transaction():
                await conn.execute(_render(path.read_text("utf-8"), embedding_dim))
                await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", version)
            applied_now.append(version)
    finally:
        await conn.close()
    return applied_now


def main() -> None:
    from neuroroute.config import Secrets, load_config

    url = Secrets().database_url
    if not url:
        raise SystemExit("DATABASE_URL is not set (see .env.example)")
    applied = asyncio.run(migrate(url.get_secret_value(), load_config().embedding.dim))
    print(f"applied: {', '.join(applied)}" if applied else "up to date")


if __name__ == "__main__":
    main()
