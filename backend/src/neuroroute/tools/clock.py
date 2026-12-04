"""Clock tool (SPEC-02): current date and time in the app's timezone.

Stdlib only (datetime + zoneinfo; `tzdata` supplies the timezone database on
Windows and slim Docker images). The time source is injected (the registry's
`now`), so tests use a frozen time.
"""

import time
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from neuroroute.tools.base import ToolResult


class Clock:
    name = "clock"

    def __init__(self, now: Callable[[], datetime]):
        self._now = now  # returns a timezone-aware datetime

    async def run(self, input: str) -> ToolResult:
        """`input` = IANA timezone name, e.g. "Asia/Kolkata"."""
        start = time.perf_counter()
        try:
            tz = ZoneInfo(input)
        except (ZoneInfoNotFoundError, ValueError):
            return ToolResult(error=f"clock: unknown timezone '{input}'")
        utc = self._now()
        local = utc.astimezone(tz)
        offset = local.strftime("%z")  # +0530
        output = {
            "timezone": input,
            "date": f"{local:%A}, {local.day} {local:%B %Y}",
            "time": f"{local:%H:%M}",
            "utc_offset": f"{offset[:3]}:{offset[3:]}",
            "iso": local.isoformat(timespec="seconds"),
            "utc_iso": utc.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds"),
        }
        ms = round((time.perf_counter() - start) * 1000, 2)
        return ToolResult(output=output, ms=ms)
