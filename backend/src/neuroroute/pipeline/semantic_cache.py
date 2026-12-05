"""Semantic cache (T-05.05, SPEC-05, D9): a repeat question returns the saved answer.

Runs after the normalizer, before the estimator. Lookup = embed the (PII-masked)
question, then the nearest entry of the *same app* younger than `ttl_hours`; a
hit needs cosine similarity >= `threshold` (strict: a wrong near-match is worse
than a miss).

Bypass (never looked up, never stored), from cheap flags + the estimator's
keyword rules (no model call): any file (image / audio / document), masked
personal data, high risk (medical / money / child safety), time-sensitive
(clock or fresh web info). Stored only if the answer passed its confidence
check and the run used no clock / web tool and ended high risk by no layer.

Best effort: an embedder or DB failure, or a lookup slower than `timeout_s`,
counts as a miss; the request is answered as usual.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

import asyncpg

from neuroroute.config import AppConfig
from neuroroute.db.pool import Database
from neuroroute.db.traces import strip_nul
from neuroroute.pipeline.estimator import rules_profile
from neuroroute.pipeline.types import (
    InferResponse,
    NormalizedRequest,
    Plan,
    StepResult,
    TaskProfile,
)
from neuroroute.providers.base import Embedder, ProviderError

log = logging.getLogger(__name__)

TIME_TOOLS = {"clock", "web_search"}

LOOKUP_SQL = """
SELECT request_id, answer, confidence, sources, created_at,
       1 - (embedding <=> $2::vector) AS similarity
FROM semantic_cache
WHERE app_id = $1 AND created_at > now() - make_interval(secs => $3)
ORDER BY embedding <=> $2::vector
LIMIT 1
"""

STORE_SQL = """
WITH old AS (
    DELETE FROM semantic_cache
    WHERE app_id = $1 AND created_at <= now() - make_interval(secs => $7)
)
INSERT INTO semantic_cache
    (app_id, embedding, normalized_text, answer, confidence, request_id, sources)
VALUES ($1, $2::vector, $3, $4, $5, $6, $8::jsonb)
"""


def skip_reason(req: NormalizedRequest, config: AppConfig) -> str | None:
    """Why this request must not use the cache, or None. No model call."""
    if not req.text.strip():
        return "empty"
    if req.has_image or req.has_audio or req.has_doc:
        return "has a file"
    if req.has_pii:
        return "has personal data"
    rules = rules_profile(req, config)
    if rules.risk == "high":
        return "high risk"
    if rules.needs_tool in TIME_TOOLS:
        return "time-sensitive"
    return None


def store_reason(response: InferResponse, profile: TaskProfile, plans: list[Plan]) -> str | None:
    """Why this answer must not be stored, or None. The estimator's judge or a
    re-plan may have found risk / tools the keyword rules missed."""
    if response.low_confidence:
        return "low confidence"
    if profile.risk == "high":
        return "high risk"
    if profile.needs_tool in TIME_TOOLS or any(
        n.tool in TIME_TOOLS for p in plans for n in p.nodes
    ):
        return "time-sensitive"
    return None


@dataclass
class Lookup:
    """Result of one lookup. `trace` goes into Trace.cache; `step` (the embedding
    call) into the steps; `vector` is reused to store the answer later."""

    trace: dict[str, Any]
    step: StepResult | None = None
    vector: list[float] | None = None
    text: str = ""  # what was embedded (masked, lower-cased, spaces collapsed)
    answer: str | None = None
    confidence: float = 0.0
    sources: list[dict[str, Any]] | None = None

    @property
    def hit(self) -> bool:
        return self.answer is not None


def _vector(v: list[float]) -> str:
    return "[" + ",".join(repr(x) for x in v) + "]"


class SemanticCache:
    def __init__(self, config: AppConfig, db: Database, embedder: Embedder):
        self._config = config
        self._cfg = config.cache
        self._db = db
        self._embedder = embedder

    async def lookup(self, req: NormalizedRequest) -> Lookup:
        reason = skip_reason(req, self._config)
        if reason:
            return Lookup(trace={"hit": False, "skipped": reason})
        text = " ".join(req.text.lower().split())  # casing / spacing don't change meaning
        t0 = time.perf_counter()
        try:
            async with asyncio.timeout(self._cfg.timeout_s):
                vector = await self._embedder.embed_query(text)
                row = await self._fetch(req.app_id, vector)
        except (ProviderError, asyncpg.PostgresError, OSError, TimeoutError, ConnectionError) as e:
            log.warning("cache lookup failed (%s): answering without cache", type(e).__name__)
            return Lookup(trace={"hit": False, "skipped": "lookup failed"})
        ms = round((time.perf_counter() - t0) * 1000, 2)
        tokens = max(1, len(text) // 4)  # rough: the embedder reports no usage
        step = StepResult(
            plan_index=-1,
            node_id="cache",
            type="cache",
            output={},
            tokens_in=tokens,
            cost_usd_est=round(tokens / 1e6 * self._config.embedding.price_in_per_1m, 10),
            ms=ms,
            provider=self._embedder.provider,
            model_id=self._embedder.model_id,
        )
        similarity = round(float(row["similarity"]), 4) if row else None
        trace: dict[str, Any] = {
            "hit": False,
            "similarity": similarity,
            "threshold": self._cfg.threshold,
        }
        if row is None or similarity < self._cfg.threshold:
            step.output = {"hit": False, "similarity": similarity}
            return Lookup(trace=trace, step=step, vector=vector, text=text)
        original = str(row["request_id"]) if row["request_id"] else None
        trace.update(
            hit=True,
            original_request_id=original,
            cached_at=row["created_at"].isoformat(),
        )
        step.output = {"hit": True, "similarity": similarity, "original_request_id": original}
        sources = row["sources"]
        return Lookup(
            trace=trace,
            step=step,
            vector=vector,
            text=text,
            answer=row["answer"],
            confidence=float(row["confidence"]),
            sources=json.loads(sources) if isinstance(sources, str) else list(sources or []),
        )

    async def _fetch(self, app_id: str, vector: list[float]) -> asyncpg.Record | None:
        pool = await self._pool()
        return await pool.fetchrow(LOOKUP_SQL, app_id, _vector(vector), self._ttl_s)

    async def store(
        self,
        req: NormalizedRequest,
        lookup: Lookup,
        response: InferResponse,
        profile: TaskProfile,
        plans: list[Plan],
    ) -> str | None:
        """Save a confident answer. Returns why it was not stored, or None."""
        if lookup.vector is None:
            return "no lookup"
        reason = store_reason(response, profile, plans)
        if reason:
            return reason
        try:
            pool = await self._pool()
            await pool.execute(
                STORE_SQL,
                req.app_id,
                _vector(lookup.vector),
                strip_nul(lookup.text),
                strip_nul(response.answer),
                response.confidence,
                response.request_id,
                self._ttl_s,
                json.dumps(strip_nul(response.sources)),
            )
        except (asyncpg.PostgresError, OSError, ConnectionError):
            log.exception("could not store cache entry for %s", response.request_id)
            return "store failed"
        return None

    @property
    def _ttl_s(self) -> float:
        return self._cfg.ttl_hours * 3600

    async def _pool(self) -> asyncpg.Pool:
        if self._db.pool is None:
            await self._db.open()
        if self._db.pool is None:
            raise ConnectionError("database is down")
        return self._db.pool
