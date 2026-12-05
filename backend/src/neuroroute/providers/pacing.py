"""Per-model requests-per-minute pacing (D65, user rule 6 Dec 2026).

Every real API call first takes a slot from its limiter: at most `rpm` calls in
any rolling 60 s window, where rpm = published limit x headroom (~90%), so we
stay under the provider's bar instead of collecting 429s. Limiters are keyed by
`limit_key`: one per provider + model, except OpenRouter ":free" models, which
share one account-wide limit (20 RPM for all free models together).

Some providers also cap tokens (Groq gpt-oss: 8K per minute, 200K per day per
model, D67): a `TokenLimiter` reserves prompt estimate + max_tokens before the
call, then settles to the real count. Over the daily budget = RateLimited at once,
so the fallback chain takes over instead of waiting until tomorrow. Counts live
in this process only (a restart starts at 0), and keep the same ~90% headroom.

`max_wait_s`: live traffic waits at most this long, then gets RateLimited so the
fallback chain can move on; eval / batch runs set it high and simply queue.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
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


def _utc_day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


@dataclass
class Reservation:
    """Tokens a call counts for, from `stamp`, on UTC `day`."""

    stamp: float
    tokens: int
    day: str


class TokenLimiter:
    """At most `tpm` tokens in any rolling 60 s window and `tpd` per UTC day."""

    def __init__(
        self,
        tpm: int,
        tpd: int | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        day: Callable[[], str] = _utc_day,
        max_wait_s: float | None = None,
        name: str = "",
    ):
        if tpm < 1 or (tpd is not None and tpd < 1):
            raise ValueError("token limits must be at least 1")
        self.tpm, self.tpd, self.name, self.max_wait_s = tpm, tpd, name, max_wait_s
        self._clock, self._sleep, self._day = clock, sleep, day
        self._window: deque[Reservation] = deque()
        self._today, self.used_today = day(), 0
        self._lock = asyncio.Lock()

    def _purge(self, now: float) -> None:
        while self._window and self._window[0].stamp <= now - WINDOW_S:
            self._window.popleft()
        if (today := self._day()) != self._today:
            self._today, self.used_today = today, 0

    def _wait_for(self, n: int, now: float) -> float:
        """Seconds until `n` more tokens fit. A call bigger than the whole minute
        budget goes alone, once the window is empty (else it would never run)."""
        used = sum(r.tokens for r in self._window)
        if used + n <= self.tpm or not self._window:
            return 0.0
        for r in self._window:
            used -= r.tokens
            if used + n <= self.tpm or used <= 0:
                return max(0.0, r.stamp + WINDOW_S - now)
        return 0.0  # not reached: the last entry leaves the window empty

    async def reserve(self, n: int) -> Reservation:
        """Wait until `n` tokens fit; returns the entry to `settle` afterwards."""
        n = max(0, int(n))
        async with self._lock:
            now = self._clock()
            self._purge(now)
            if self.tpd is not None and self.used_today + n > self.tpd:
                raise RateLimited(
                    f"paced: {self.name or 'model'} daily token budget used "
                    f"({self.used_today}/{self.tpd})"
                )
            total = 0.0
            while (wait := self._wait_for(n, now)) > 0:
                if self.max_wait_s is not None and total + wait > self.max_wait_s:
                    raise RateLimited(
                        f"paced: {self.name or 'model'} at {self.tpm} tokens/min, room in "
                        f"{total + wait:.0f}s (> {self.max_wait_s:g}s)"
                    )
                await self._sleep(wait)
                total += wait
                now = self._clock()
                self._purge(now)
            if total and (waits := _WAITS.get()) is not None:
                waits.append(total)
            entry = Reservation(self._clock(), n, self._today)
            self._window.append(entry)
            self.used_today += n
            return entry

    def settle(self, entry: Reservation, actual: int) -> None:
        """Replace the reservation with the real token count (0 = refund).
        Across a UTC day change the call counts fully for the new day."""
        actual = max(0, int(actual))
        self._purge(self._clock())
        if entry.day == self._today:
            self.used_today = max(0, self.used_today + actual - entry.tokens)
        else:
            self.used_today += actual
        entry.tokens = actual


def estimate_tokens(args: tuple, kwargs: dict) -> int:
    """generate(messages, ..., max_tokens=...): ~4 characters per token + the cap."""
    messages = kwargs.get("messages", args[0] if args else [])
    chars = sum(len(getattr(m, "content", "") or "") for m in messages)
    return chars // 4 + 1 + int(kwargs.get("max_tokens", 1024))


class Paced:
    """Wraps a client; the named async methods take a limiter slot first (and,
    with `tokens`, a token reservation for `generate`). Everything else
    (model_id, provider, ...) passes through."""

    def __init__(
        self,
        inner: Any,
        limiter: RpmLimiter,
        methods: Iterable[str],
        tokens: TokenLimiter | None = None,
    ):
        self.inner, self.limiter, self.tokens = inner, limiter, tokens
        self._methods = frozenset(methods)

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.inner, name)
        if name not in self._methods:
            return attr

        async def paced(*args: Any, **kwargs: Any) -> Any:
            if self.tokens is None or name != "generate":
                await self.limiter.acquire()
                return await attr(*args, **kwargs)
            # tokens first: a full daily budget must not use up a request slot
            entry = await self.tokens.reserve(estimate_tokens(args, kwargs))
            try:
                await self.limiter.acquire()
                result = await attr(*args, **kwargs)
            except RateLimited:
                self.tokens.settle(entry, 0)  # refused: the provider counted nothing
                raise
            # other errors (timeout, 5xx) keep the reservation: may have been counted
            self.tokens.settle(entry, result.tokens_in + result.tokens_out)
            return result

        return paced
