"""Clock tool (SPEC-02): current date and time in the app's timezone.

Stdlib only (datetime + zoneinfo; `tzdata` supplies the timezone database on
Windows and slim Docker images). The time source is injected (the registry's
`now`), so tests use a frozen time.
"""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
from zoneinfo import ZoneInfo, available_timezones

from neuroroute.tools.base import ToolResult


@cache
def _known() -> frozenset[str]:
    return frozenset(available_timezones())


def known_timezone(tz: str) -> bool:
    """Exact IANA name ("Asia/Kolkata"). Checked against the list, not by trying
    to load it: ZoneInfo() reads files, so "asia/kolkata" can load on a
    case-insensitive disk (Windows/macOS) but fail in Linux Docker, and odd
    strings ("../x", "/etc/localtime") must never reach the file system."""
    return tz in _known()


class Clock:
    name = "clock"

    def __init__(self, now: Callable[[], datetime]):
        self._now = now  # should return a timezone-aware datetime; naive = UTC

    async def run(self, input: str) -> ToolResult:
        """`input` = IANA timezone name, e.g. "Asia/Kolkata"."""
        start = time.perf_counter()
        if not known_timezone(input):
            return ToolResult(error=f"clock: unknown timezone '{input}'")
        tz = ZoneInfo(input)
        utc = self._now()
        if utc.tzinfo is None:  # naive: astimezone() would read it as the server's zone
            utc = utc.replace(tzinfo=UTC)
        local = utc.astimezone(tz)
        offset = local.strftime("%z")  # +0530
        output = {
            "timezone": input,
            "date": f"{local:%A}, {local.day} {local:%B %Y}",
            "time": f"{local:%H:%M}",
            "utc_offset": f"{offset[:3]}:{offset[3:]}",
            "iso": local.isoformat(timespec="seconds"),
            "utc_iso": utc.astimezone(UTC).isoformat(timespec="seconds"),
        }
        ms = round((time.perf_counter() - start) * 1000, 2)
        return ToolResult(output=output, ms=ms)
