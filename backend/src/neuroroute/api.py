"""HTTP routes for inference: POST /v1/infer (SSE stream arrives in T-01.08)."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from neuroroute.pipeline.normalizer import InputError
from neuroroute.pipeline.pipeline import Pipeline, PipelineError
from neuroroute.pipeline.types import InferRequest, InferResponse

router = APIRouter()


@router.post("/v1/infer", response_model=InferResponse)
async def infer(body: InferRequest, request: Request):
    pipeline: Pipeline = request.app.state.pipeline
    try:
        return await pipeline.run(body)
    except InputError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    except PipelineError as e:
        # 502: the gateway worked but every upstream model failed.
        return JSONResponse(status_code=502, content={"detail": str(e), "request_id": e.request_id})
