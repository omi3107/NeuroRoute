import asyncio

import asyncpg

from neuroroute.db.migrate import MIGRATIONS_DIR, migrate

TABLES = {
    "requests",
    "traces",
    "documents",
    "chunks",
    "semantic_cache",
    "rate_limits",
    "api_keys",
    "eval_runs",
    "eval_results",
    "schema_migrations",
}


async def _fetch(url, sql):
    conn = await asyncpg.connect(url)
    try:
        return await conn.fetch(sql)
    finally:
        await conn.close()


def test_all_migrations_applied_on_empty_db(db_url):
    rows = asyncio.run(_fetch(db_url, "SELECT version FROM schema_migrations ORDER BY version"))
    assert [r["version"] for r in rows] == sorted(p.stem for p in MIGRATIONS_DIR.glob("*.sql"))
    tables = asyncio.run(
        _fetch(db_url, "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    )
    assert {r["tablename"] for r in tables} >= TABLES


def test_rerun_is_a_no_op(db_url, config):
    assert asyncio.run(migrate(db_url, config.embedding.dim)) == []


def test_vector_columns_use_configured_dim(db_url, config):
    rows = asyncio.run(
        _fetch(
            db_url,
            """
        SELECT c.relname AS tbl, format_type(a.atttypid, a.atttypmod) AS type
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        WHERE a.attname = 'embedding' AND c.relname IN ('chunks', 'semantic_cache')""",
        )
    )
    assert {r["type"] for r in rows} == {f"vector({config.embedding.dim})"}


def test_chunk_full_text_column_is_generated(db_url):
    async def go():
        conn = await asyncpg.connect(db_url)
        try:
            async with conn.transaction():
                doc = await conn.fetchval(
                    "INSERT INTO documents (app_id, title, content_hash) "
                    "VALUES ('t', 'Phonics', 'h1') RETURNING id"
                )
                await conn.execute(
                    "INSERT INTO chunks (document_id, app_id, content) "
                    "VALUES ($1, 't', 'Lesson three teaches blending sounds')",
                    doc,
                )
                hit = await conn.fetchval(
                    "SELECT count(*) FROM chunks WHERE app_id = 't' "
                    "AND tsv @@ plainto_tsquery('english', 'blend')"
                )
                raise _Rollback(hit)
        finally:
            await conn.close()

    class _Rollback(Exception):
        pass

    try:
        asyncio.run(go())
    except _Rollback as r:
        assert r.args[0] == 1


def test_rerun_with_a_different_embedding_dim_fails_loudly(db_url, config):
    import pytest

    with pytest.raises(RuntimeError, match="embedding dim"):
        asyncio.run(migrate(db_url, config.embedding.dim + 1))
