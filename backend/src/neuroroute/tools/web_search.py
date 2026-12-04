"""Web search tool (SPEC-02, D15): top results as numbered sources [1], [2]...

The search client (Tavily in production, a fake in tests) comes from the
provider registry's `WebSearch` role. Failures (timeout, 429, no key, no
results) become a tool error: the answer still continues, with the reason.
"""

import time
from urllib.parse import urlsplit

from neuroroute.providers.base import ProviderError, WebSearch
from neuroroute.tools.base import ToolResult

SNIPPET_CHARS = 600  # keeps the prompt small; enough for the model to cite
TITLE_CHARS = 200
QUERY_CHARS = 400  # Tavily rejects very long queries; the start holds the question


class WebSearchTool:
    name = "web_search"

    def __init__(self, client: WebSearch | None, max_results: int = 5):
        self._client = client
        self._max_results = max_results

    async def run(self, input: str) -> ToolResult:
        """`input` = the search query (the user's PII-masked text)."""
        if self._client is None:
            return ToolResult(error="web_search: not configured")
        query = " ".join(input.split())[:QUERY_CHARS]
        if not query:
            return ToolResult(error="web_search: empty query")
        start = time.perf_counter()
        try:
            hits = await self._client.search(query, max_results=self._max_results)
        except ProviderError as e:
            return ToolResult(error=f"web_search: {e}", ms=_ms(start))
        sources: list[dict] = []
        seen: set[str] = set()
        for h in hits:
            # Only http(s) links reach the UI ("javascript:" would be an XSS link);
            # the same page twice wastes a numbered slot.
            if not _is_web_url(h.url) or h.url in seen:
                continue
            seen.add(h.url)
            title = " ".join((h.title or "").split())[:TITLE_CHARS]
            sources.append(
                {
                    "n": len(sources) + 1,
                    "title": title or urlsplit(h.url).hostname,
                    "url": h.url,
                    "snippet": " ".join((h.snippet or "").split())[:SNIPPET_CHARS],
                }
            )
            if len(sources) == self._max_results:
                break
        if not sources:
            return ToolResult(error="web_search: no results", ms=_ms(start))
        return ToolResult(output={"results": sources}, sources=sources, ms=_ms(start))


def _is_web_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:  # e.g. a malformed IPv6 host
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname)


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)
