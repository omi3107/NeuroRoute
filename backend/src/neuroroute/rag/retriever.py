"""Retriever, search part (T-03.02): hybrid search fused with RRF in one SQL query.

    query -> embed -> [pgvector cosine top-K] + [full-text top-K] -> RRF -> parents

Both sides search **children** of one app only (metadata filter by `app_id`;
temporary upload chunks excluded, unless an `upload_id` asks for exactly that
upload's chunks, T-04.02). RRF score = sum over the sides that found a
chunk of 1 / (rrf_k + rank), so a chunk both sides like rises to the top. The
best children are then grouped by parent: the model reads parent sections,
numbered [1], [2]... as sources. Between the two, a cross-encoder re-ranks the
candidates (T-03.03, `rag/rerank.py`); if no re-ranker works, RRF order is kept.
"""

from dataclasses import dataclass, field
from typing import Any

import asyncpg

from neuroroute.config import RagConfig
from neuroroute.db.pool import Database
from neuroroute.providers.base import Embedder, ProviderError
from neuroroute.rag.rerank import FallbackReranker

SNIPPET_CHARS = 300

# Keyword side uses OR between the query's words (plainto_tsquery ANDs them, and a
# whole question rarely has every word in one chunk); ts_rank_cd still ranks
# chunks with more matching words higher.
HYBRID_SQL = """
WITH q AS (
    SELECT $2::vector AS v,
           nullif(replace(plainto_tsquery('english', $3)::text, '&', '|'), '')::tsquery AS tq
),
vec AS (
    SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> q.v, c.id) AS r
    FROM chunks c, q
    WHERE c.app_id = $1 AND c.embedding IS NOT NULL
      AND c.ephemeral = ($6::uuid IS NOT NULL) AND ($6::uuid IS NULL OR c.request_id = $6::uuid)
    ORDER BY c.embedding <=> q.v, c.id
    LIMIT $4
),
kw AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.tq) DESC, c.id) AS r
    FROM chunks c, q
    WHERE c.app_id = $1 AND c.embedding IS NOT NULL
      AND c.ephemeral = ($6::uuid IS NOT NULL) AND ($6::uuid IS NULL OR c.request_id = $6::uuid)
      AND q.tq IS NOT NULL AND c.tsv @@ q.tq
    ORDER BY ts_rank_cd(c.tsv, q.tq) DESC, c.id
    LIMIT $4
),
fused AS (
    SELECT id,
           sum(1.0 / ($5 + r)) AS score,
           min(r) FILTER (WHERE side = 'vec') AS vector_rank,
           min(r) FILTER (WHERE side = 'kw') AS keyword_rank
    FROM (SELECT id, r, 'vec' AS side FROM vec UNION ALL SELECT id, r, 'kw' FROM kw) s
    GROUP BY id
)
SELECT c.id, c.parent_id, c.app_id, c.content, c.metadata,
       p.content AS parent_content, d.title, d.metadata AS doc_metadata,
       f.score, f.vector_rank, f.keyword_rank
FROM fused f
JOIN chunks c ON c.id = f.id
JOIN documents d ON d.id = c.document_id
LEFT JOIN chunks p ON p.id = c.parent_id
ORDER BY f.score DESC, c.id
LIMIT $4
"""


@dataclass
class Hit:
    """One child chunk found by the hybrid search."""

    chunk_id: str
    parent_id: str | None
    app_id: str
    content: str
    parent_content: str | None
    title: str
    metadata: dict[str, Any]
    doc_metadata: dict[str, Any]
    score: float
    vector_rank: int | None
    keyword_rank: int | None
    rerank_score: float | None = None


@dataclass
class SearchResult:
    query: str
    hits: list[Hit] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    # which re-ranker ran: {"used": hf|local|none, "model_id", "ms", "fallback_reason"}
    rerank: dict[str, Any] | None = None


def _vector(v: list[float]) -> str:
    return "[" + ",".join(repr(x) for x in v) + "]"


def _json(value: Any) -> dict[str, Any]:
    import json

    if isinstance(value, str):
        value = json.loads(value)
    return value if isinstance(value, dict) else {}


def to_sources(hits: list[Hit], max_sources: int) -> list[dict[str, Any]]:
    """Best hit per parent section, in rank order, numbered from 1."""
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    for h in hits:
        key = h.parent_id or h.chunk_id
        if key in seen:
            continue
        seen.add(key)
        url = h.doc_metadata.get("source_url")
        sources.append(
            {
                "n": len(sources) + 1,
                "kind": "doc",
                "title": h.title,
                "section": h.metadata.get("section") or h.title,
                "source": h.metadata.get("source"),
                "url": url
                if isinstance(url, str) and url.startswith(("http://", "https://"))
                else None,
                "snippet": " ".join(h.content.split())[:SNIPPET_CHARS],
                "text": h.parent_content or h.content,
                "chunk_id": h.chunk_id,
                "parent_id": h.parent_id,
                "score": round(h.score, 6),  # RRF
                "rerank_score": None if h.rerank_score is None else round(h.rerank_score, 4),
            }
        )
        if len(sources) == max_sources:
            break
    return sources


class Retriever:
    def __init__(
        self,
        db: Database,
        embedder: Embedder,
        config: RagConfig,
        reranker: FallbackReranker | None = None,
    ):
        self._db = db
        self._embedder = embedder
        self._config = config
        self._reranker = reranker if config.rerank else None

    @property
    def embedder(self) -> Embedder:
        return self._embedder

    async def search(
        self, app_id: str, query: str, *, upload_id: str | None = None
    ) -> SearchResult:
        """Hybrid search over one app's chunks. Raises ProviderError if the
        embedder or the database fails."""
        query = " ".join(query.split())
        result = SearchResult(query=query)
        if not query:
            return result
        vector = await self._embedder.embed_query(query)
        if self._db.pool is None:
            await self._db.open()
        if self._db.pool is None:
            raise ProviderError("retrieve: database unavailable")
        try:
            rows = await self._db.pool.fetch(
                HYBRID_SQL,
                app_id,
                _vector(vector),
                query,
                self._config.candidates,
                self._config.rrf_k,
                upload_id,
            )
        except (asyncpg.PostgresError, OSError) as e:
            raise ProviderError(f"retrieve: database error ({type(e).__name__})") from e
        result.hits = [
            Hit(
                chunk_id=str(r["id"]),
                parent_id=str(r["parent_id"]) if r["parent_id"] else None,
                app_id=r["app_id"],
                content=r["content"],
                parent_content=r["parent_content"],
                title=r["title"],
                metadata=_json(r["metadata"]),
                doc_metadata=_json(r["doc_metadata"]),
                score=float(r["score"]),
                vector_rank=r["vector_rank"],
                keyword_rank=r["keyword_rank"],
            )
            for r in rows
        ]
        if self._reranker is not None and result.hits:
            rr = await self._reranker.rerank(query, [h.content for h in result.hits])
            result.rerank = {
                "used": rr.used,
                "model_id": rr.model_id,
                "ms": rr.ms,
                "fallback_reason": rr.fallback_reason,
            }
            if rr.scores is not None:
                for h, s in zip(result.hits, rr.scores, strict=True):
                    h.rerank_score = s
                # stable sort: equal scores keep their RRF order
                result.hits.sort(key=lambda h: h.rerank_score, reverse=True)
        result.sources = to_sources(result.hits, self._config.max_sources)
        return result
