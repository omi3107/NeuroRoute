"""HTTP routes for inference.

- `POST /v1/infer`: run the pipeline, return the answer + full trace as JSON.
- `POST /v1/infer/stream`: same pipeline, but each stage is pushed live as a
  Server-Sent Event (SSE: the server writes `event:` / `data:` lines on one open
  HTTP response). Events: normalized, profile, plan, node_start, node_end,
  confidence, escalate, final, error. Payloads are the same objects as in the
  trace; `final` is exactly the /v1/infer response body.

Both need an app API key (T-05.02, `gateway.py`): 401 no/bad key, 403 key for
another app, 429 over the app's per-minute limit, 503 key store down.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse

from neuroroute.gateway import resolve_app
from neuroroute.pipeline.normalizer import InputError
from neuroroute.pipeline.pipeline import Pipeline, PipelineError
from neuroroute.pipeline.types import InferRequest, InferResponse

log = logging.getLogger(__name__)
router = APIRouter()

PING_EVERY_S = 15.0  # keep-alive comment so proxies don't close a quiet stream
_DONE = object()  # end-of-stream marker on the queue


@router.post("/v1/infer", response_model=InferResponse)
async def infer(body: InferRequest, request: Request):
    pipeline: Pipeline = request.app.state.pipeline
    body = body.model_copy(update={"app_id": await resolve_app(request, body.app_id)})
    try:
        return await pipeline.run(body)
    except InputError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except PipelineError as e:
        # 502: the gateway worked but every upstream model failed.
        return JSONResponse(status_code=502, content={"detail": str(e), "request_id": e.request_id})


def sse(event: str, data: Any, event_id: int) -> str:
    """One SSE frame. JSON is on one line, so a single `data:` line is enough."""
    return f"id: {event_id}\nevent: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/v1/infer/stream")
async def infer_stream(body: InferRequest, request: Request):
    pipeline: Pipeline = request.app.state.pipeline
    body = body.model_copy(update={"app_id": await resolve_app(request, body.app_id)})
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: str, payload: dict) -> None:
        await queue.put((event, payload))

    async def run() -> None:
        try:
            await pipeline.run(body, emit=emit)
        except (InputError, PipelineError):
            raise  # InputError -> 4xx below; PipelineError already sent an `error` event
        except Exception as e:  # never leave the client hanging without an end event
            log.exception("stream pipeline crashed")
            await queue.put(("error", {"detail": f"internal error: {type(e).__name__}"}))
        finally:
            await queue.put(_DONE)

    task = asyncio.create_task(run())

    # Bad input fails before the first event: answer with a normal 4xx, not a stream.
    first = await queue.get()
    if first is _DONE:
        await asyncio.wait([task])
        if isinstance(e := task.exception(), InputError):
            raise HTTPException(status_code=e.status_code, detail=str(e))

    async def frames() -> AsyncIterator[str]:
        event_id = 0
        item = first
        try:
            while item is not _DONE:
                event, payload = item
                event_id += 1
                yield sse(event, payload, event_id)
                while True:
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=PING_EVERY_S)
                        break
                    except TimeoutError:
                        yield ": ping\n\n"
        finally:
            if not task.done():  # client went away: stop paying for model calls
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError, InputError, PipelineError):
                await task

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
