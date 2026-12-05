"""Numbered sources for one plan: documents (uploaded doc via doc_read, app docs
via retrieve, in plan order) first, then web search results, numbered [1], [2]...

`generate` (prompt), the confidence check (citations signal) and the API
response all number sources with this one function, so [n] means the same
source everywhere.
"""

from collections.abc import Iterable
from typing import Any

# Step types whose outputs can carry sources.
EVIDENCE_STEPS = ("doc_read", "retrieve", "tool")


def numbered_sources(outputs: Iterable[Any]) -> list[dict[str, Any]]:
    """Sources from evidence node outputs (any order), renumbered from 1.
    Docs come before web results; other outputs are ignored."""
    docs: list[dict[str, Any]] = []
    web: list[dict[str, Any]] = []
    for out in outputs:
        if not isinstance(out, dict) or not (out.get("sources") or out.get("web_sources")):
            continue
        if out.get("node") == "doc_read":  # the user's uploaded document (T-04.02)
            docs += [{**s, "kind": "doc", "upload": True} for s in out["sources"]]
        elif out.get("node") == "retrieve":
            docs += [{**s, "kind": "doc"} for s in out["sources"]]
            # CRAG switched to web search (D42): its results count as web sources
            web += [{**s, "kind": "web"} for s in out.get("web_sources") or []]
        elif out.get("tool") == "web_search":
            web += [{**s, "kind": "web"} for s in out["sources"]]
    return [{**s, "n": i} for i, s in enumerate(docs + web, start=1)]


def abstained(output: Any) -> bool:
    """A retrieve output where the corrective check said "not in my knowledge" (D42)."""
    return (
        isinstance(output, dict)
        and output.get("node") == "retrieve"
        and (output.get("crag") or {}).get("action") == "not_in_knowledge"
    )


def should_abstain(outputs: Iterable[Any]) -> bool:
    """Give the fixed "not in my knowledge" reply: the corrective check found the
    app's docs don't cover it AND no other node (e.g. the user's uploaded doc,
    T-04.02) brought any source to answer from."""
    outputs = list(outputs)
    return any(abstained(o) for o in outputs) and not numbered_sources(outputs)
