"""Per-model requests-per-minute pacing (D65, user rule 6 Dec 2026).

Every real API call first takes a slot from its limiter: at most `rpm` calls in
any rolling 60 s window, where rpm = published limit x headroom (~90%), so we
stay under the provider's bar instead of collecting 429s. Limiters are keyed by
`limit_key`: one per provider + model, except OpenRouter ":free" models, which
share one account-wide limit (20 RPM for all free models together).

`max_wait_s`: live traffic waits at most this long, then gets RateLimited so the
fallback chain can move on; eval / batch runs set it high and simply queue.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from typing import Any

from neuroroute.providers.base import RateLimited

WINDOW_S = 60.0

# Seconds this request spent queued for a pacing slot. Evals subtract it from
# latency and time budgets: the queue is an artefact of running hundreds of items
# back to back on a free tier, not something a live user meets at normal traffic.
_WAITS: ContextVar[list[float] | None] = ContextVar("pacing_waits", default=None)


def track_waits() -> list[float]:
    """Start counting pacing waits for the current request (and its sub-tasks)."""
    waits: list[float] = []
    _WAITS.set(waits)
    return waits


def waited_s() -> float:
    waits = _WAITS.get()
    return sum(waits) if waits else 0.0


def limit_key(provider: str, model_id: str) -> str:
    """Which published limit a call counts against."""
    if provider == "openrouter" and model_id.endswith(":free"):
        return "openrouter:free"
    return f"{provider}:{model_id}"


class RpmLimiter:
    def __init__(
        self,
        rpm: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_wait_s: float | None = None,
        name: str = "",
    ):
        if rpm < 1:
            raise ValueError("rpm must be at least 1")
        self.rpm, self.name, self.max_wait_s = rpm, name, max_wait_s
        self._clock, self._sleep = clock, sleep
        self._stamps: deque[float] = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """Wait for a free slot; returns seconds waited. Calls are served in order."""
        async with self._lock:
            now = self._clock()
            while self._stamps and self._stamps[0] <= now - WINDOW_S:
                self._stamps.popleft()
            wait = 0.0
            if len(self._stamps) >= self.rpm:
                wait = self._stamps[0] + WINDOW_S - now
                if self.max_wait_s is not None and wait > self.max_wait_s:
                    raise RateLimited(
                        f"paced: {self.name or 'model'} at {self.rpm}/min, next slot in "
                        f"{wait:.0f}s (> {self.max_wait_s:g}s)"
                    )
                await self._sleep(wait)
                self._stamps.popleft()
                if (waits := _WAITS.get()) is not None:
                    waits.append(wait)
            self._stamps.append(self._clock())
            return wait


class Paced:
    """Wraps a client; the named async methods take a limiter slot first.
    Everything else (model_id, provider, ...) passes through."""

    def __init__(self, inner: Any, limiter: RpmLimiter, methods: Iterable[str]):
        self.inner, self.limiter = inner, limiter
        self._methods = frozenset(methods)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.inner, name)
        if name not in self._methods:
            return attr

        async def paced(*args: Any, **kwargs: Any) -> Any:
            await self.limiter.acquire()
            return await attr(*args, **kwargs)

        return paced
