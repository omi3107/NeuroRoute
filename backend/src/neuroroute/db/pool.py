"""Async connection pool, injected into the app factory (tests pass their own)."""

import asyncio

import asyncpg


class Database:
    def __init__(self, dsn: str, *, min_size: int = 1, max_size: int = 5):
        self._dsn = dsn
        self._min, self._max = min_size, max_size
        self.pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()  # two health checks at once must not open two pools

    async def open(self) -> None:
        """Try to open the pool. If the DB is down, stay closed so the app
        still starts and /health can report db: down. No-op if already open."""
        async with self._lock:
            if self.pool is not None:
                return
            try:
                self.pool = await asyncpg.create_pool(
                    self._dsn, min_size=self._min, max_size=self._max, timeout=5
                )
            except Exception:  # unreachable, bad auth, timeout... all mean "down"
                self.pool = None

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def ping(self, timeout: float = 2.0) -> bool:
        """True if `SELECT 1` works within `timeout` seconds (re-open included)."""
        try:
            async with asyncio.timeout(timeout):
                if self.pool is None:
                    await self.open()  # DB may have come back since startup
                    if self.pool is None:
                        return False
                return await self.pool.fetchval("SELECT 1") == 1
        except Exception:  # a health check must never crash; any failure = down
            return False
