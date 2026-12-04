"""Save one request + its full trace (tables from migration 001_core)."""

import json
from typing import Any

from neuroroute.db.pool import Database
from neuroroute.pipeline.types import Trace


def strip_nul(value: Any) -> Any:
    """Postgres text/jsonb can't hold the NUL character (U+0000); a model reply
    with one would make the save fail. Drop it from every string."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [strip_nul(v) for v in value]
    if isinstance(value, dict):
        return {k: strip_nul(v) for k, v in value.items()}
    return value


async def save_request(
    db: Database,
    *,
    request_id: str,
    app_id: str,
    input_text: str,
    input_types: list[str],
    answer: str | None,
    confidence: float | None,
    low_confidence: bool | None,
    status: str,
    trace: Trace,
) -> None:
    """One row in `requests`, one in `traces`, in one transaction.
    Raises if the DB is unreachable; the caller decides what to do."""
    if db.pool is None:
        await db.open()
    if db.pool is None:
        raise ConnectionError("database is down")
    t = strip_nul(trace.model_dump(mode="json"))
    async with db.pool.acquire() as conn, conn.transaction():
        await conn.execute(
            """INSERT INTO requests (id, app_id, input_text, input_types, answer, confidence,
                   low_confidence, status, cost_usd_est, total_ms, tokens_in, tokens_out)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)""",
            request_id,
            app_id,
            strip_nul(input_text),
            input_types,
            strip_nul(answer),
            confidence,
            low_confidence,
            status,
            trace.totals.cost_usd_est,
            round(trace.totals.ms),
            trace.totals.tokens["in"],
            trace.totals.tokens["out"],
        )
        await conn.execute(
            """INSERT INTO traces (request_id, normalized, profile, plans, steps, escalations, stop)
               VALUES ($1, $2::jsonb, $3::jsonb, $4::jsonb, $5::jsonb, $6::jsonb, $7::jsonb)""",
            request_id,
            json.dumps(t["normalized"]),
            json.dumps(t["profile"]),
            json.dumps(t["plans"]),
            json.dumps(t["steps"]),
            json.dumps(t["escalations"]),
            json.dumps(t["stop"]),
        )
