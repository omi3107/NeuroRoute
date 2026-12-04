"""Web search tool (SPEC-02, D15): top results as numbered sources [1], [2]...

The search client (Tavily in production, a fake in tests) comes from the
provider registry's `WebSearch` role. Failures (timeout, 429, no key, no
results) become a tool error: the answer still continues, with the reason.
"""

import time

from neuroroute.providers.base import ProviderError, WebSearch
from neuroroute.tools.base import ToolResult

SNIPPET_CHARS = 600  # keeps the prompt small; enough for the model to cite


class WebSearchTool:
    name = "web_search"

    def __init__(self, client: WebSearch | None, max_results: int = 5):
        self._client = client
        self._max_results = max_results

    async def run(self, input: str) -> ToolResult:
        """`input` = the search query (the user's PII-masked text)."""
        if self._client is None:
            return ToolResult(error="web_search: not configured")
        start = time.perf_counter()
        try:
            hits = await self._client.search(input, max_results=self._max_results)
        except ProviderError as e:
            return ToolResult(error=f"web_search: {e}", ms=_ms(start))
        if not hits:
            return ToolResult(error="web_search: no results", ms=_ms(start))
        sources = [
            {
                "n": i,
                "title": h.title.strip(),
                "url": h.url,
                "snippet": " ".join(h.snippet.split())[:SNIPPET_CHARS],
            }
            for i, h in enumerate(hits[: self._max_results], start=1)
        ]
        return ToolResult(output={"results": sources}, sources=sources, ms=_ms(start))


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
