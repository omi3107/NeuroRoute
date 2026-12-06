"""Pipeline: wires the stages, emits events, saves the trace.

Normalizer -> [semantic cache: hit = done] -> Estimator -> Planner ->
[Executor -> Confidence (check node) -> Controller] loop until Stop / BudgetStop.
Stateless: nothing is kept between requests (except the cache table).
"""

import asyncio
import logging
import time
import uuid

from neuroroute.config import AppConfig, AppProfile
from neuroroute.db.pool import Database
from neuroroute.db.traces import save_request
from neuroroute.pipeline.audio_input import HeardAudio, clean_audio
from neuroroute.pipeline.classifier import build_layer
from neuroroute.pipeline.confidence import ConfidenceChecker, cited_numbers
from neuroroute.pipeline.controller import Controller
from neuroroute.pipeline.estimator import Estimator, rules_profile
from neuroroute.pipeline.executor import EventSink, Executor
from neuroroute.pipeline.judge import JudgeLayer
from neuroroute.pipeline.normalizer import InputError, Normalizer
from neuroroute.pipeline.planner import Planner, apply_app_profile
from neuroroute.pipeline.semantic_cache import Lookup, SemanticCache
from neuroroute.pipeline.sources import EVIDENCE_STEPS, numbered_sources
from neuroroute.pipeline.types import (
    AppUsed,
    BudgetStop,
    Confidence,
    Decision,
    ExecutionResult,
    InferRequest,
    InferResponse,
    NormalizedRequest,
    Plan,
    Replan,
    StepResult,
    Stop,
    Totals,
    Trace,
    Usage,
)
from neuroroute.providers.base import ProviderError
from neuroroute.providers.pacing import track_waits, waited_s
from neuroroute.providers.registry import ProviderRegistry
from neuroroute.rag.rerank import FallbackReranker
from neuroroute.rag.retriever import Retriever
from neuroroute.rag.upload import remove_upload

log = logging.getLogger(__name__)


class PipelineError(Exception):
    """No answer could be produced. The trace is still saved under `request_id`."""

    def __init__(self, message: str, request_id: str):
        super().__init__(message)
        self.request_id = request_id


class Pipeline:
    def __init__(self, config: AppConfig, registry: ProviderRegistry, db: Database | None):
        self._config = config
        self._db = db
        self._registry = registry
        self.normalizer = Normalizer(config)
        # rules -> fine-tuned classifier (if its model is there) -> LLM judge when unsure
        classifier = build_layer(config)
        layers = [classifier] if classifier else []
        self.estimator = Estimator(config, layers=[*layers, JudgeLayer(config, registry)])
        self.checker = ConfidenceChecker(config, registry)
        retriever = (
            Retriever(
                db,
                registry.embedder,
                config.rag,
                FallbackReranker(
                    registry.reranker,
                    registry.local_reranker,
                    timeout_s=config.rag.reranker_timeout_s,
                ),
            )
            if db is not None and registry.embedder is not None
            else None
        )
        self.executor = Executor(config, registry, self.checker, retriever=retriever, db=db)
        self.planner = Planner(config, available=self.executor.node_types)
        self.controller = Controller(config, self.planner)
        self.cache = (
            SemanticCache(config, db, registry.embedder)
            if config.cache.enabled and db is not None and registry.embedder is not None
            else None
        )

    def _elapsed_ms(self, start: float) -> float:
        """Wall time since `start`, minus pacing queue time when the config says so
        (eval runs, D65)."""
        ms = (time.perf_counter() - start) * 1000
        if not self._config.pacing.count_wait_in_latency:
            ms -= waited_s() * 1000
        return max(ms, 0.0)

    async def run(self, req: InferRequest, emit: EventSink | None = None) -> InferResponse:
        """Raises InputError (bad input, nothing saved) or PipelineError (no answer)."""
        start = time.perf_counter()
        track_waits()
        app = self._config.apps.get(req.app_id)
        if app is None:
            raise InputError(f"unknown app_id '{req.app_id}'")
        heard, pre_steps = (None, []) if req.audio is None else await self._hear(req.audio)
        # cleaners do CPU work (PDF render, image resize): keep the event loop free
        normalized = await asyncio.to_thread(self.normalizer.normalize, req, heard)
        request_id = str(uuid.uuid4())
        try:
            return await self._run(req, normalized, app, request_id, start, emit, pre_steps)
        finally:
            if normalized.has_doc and self._db is not None:
                # the upload's temporary index lives only as long as its request
                await remove_upload(self._db, request_id)

    async def _hear(self, audio: str) -> tuple[HeardAudio, list[StepResult]]:
        """Audio -> 16 kHz mono WAV (ffmpeg, in a thread) -> transcript (T-04.04).
        Limits are checked before the paid STT call. STT failure -> 502."""
        clip = await asyncio.to_thread(clean_audio, audio, limits=self._config.limits)
        stt = self._registry.speech_to_text
        spec = self._config.speech_to_text
        if stt is None:
            raise InputError("speech-to-text is not configured", status_code=503)
        t0 = time.perf_counter()
        try:
            transcript = await stt.transcribe(clip.wav, "audio/wav")
        except ProviderError as e:
            raise InputError(f"speech-to-text failed: {e}"[:300], status_code=502) from None
        billed_s = max(clip.duration_s, spec.min_billed_s)
        step = StepResult(
            plan_index=-1,
            node_id="stt",
            type="stt",
            output={
                "transcript_chars": len(transcript.text),
                "audio_lang": transcript.language,
                "duration_s": clip.duration_s,
            },
            cost_usd_est=round(billed_s / 3600 * spec.price_per_hour, 10),
            ms=round((time.perf_counter() - t0) * 1000, 2),
            provider=stt.provider,
            model_id=spec.model,
        )
        return HeardAudio(clip=clip, transcript=transcript), [step]

    async def _run(
        self,
        req: InferRequest,
        normalized: NormalizedRequest,
        app: AppProfile,
        request_id: str,
        start: float,
        emit: EventSink | None,
        pre_steps: list[StepResult] | None = None,
    ) -> InferResponse:
        async def send(event: str, payload: dict) -> None:
            if emit:
                await emit(event, payload)

        app_used = AppUsed(
            app_id=req.app_id,
            name=app.name,
            quality_bar=app.quality_bar,
            cost_cap_usd=app.cost_cap_usd,
            latency_target_ms=app.latency_target_ms,
            safety_level=app.safety_level,
        )
        await send("app", app_used.model_dump(mode="json"))
        await send("normalized", normalized.model_dump(mode="json"))
        for step in pre_steps or []:  # speech-to-text, if audio was sent
            await send("node_end", step.model_dump(mode="json"))
        lookup: Lookup | None = None
        if self.cache is not None:
            lookup = await self.cache.lookup(normalized)
            if lookup.step:
                pre_steps = [*(pre_steps or []), lookup.step]
                await send("node_end", lookup.step.model_dump(mode="json"))
            await send("cache", lookup.trace)
            if lookup.hit:
                return await self._cache_hit(
                    lookup, normalized, app, app_used, request_id, start, send, pre_steps
                )
        profile, estimate_steps = await self.estimator.estimate(normalized)
        profile = apply_app_profile(profile, app)
        for step in estimate_steps:  # the judge call, if it ran (no plan node -> no node_start)
            await send("node_end", step.model_dump(mode="json"))
        await send("profile", profile.model_dump(mode="json"))
        plan: Plan = self.planner.plan(profile, app, req.budget)

        plans: list[Plan] = []
        steps: list[StepResult] = [*(pre_steps or []), *estimate_steps]  # stt, judge
        escalations: list[dict] = []
        best: ExecutionResult | None = None
        decision: Decision = Stop(reason="no plan ran")
        while True:
            plans.append(plan)
            await send("plan", plan.model_dump(mode="json"))
            result = await self.executor.run(
                plan,
                normalized,
                profile,
                app,
                plan_index=len(plans) - 1,
                prior_steps=steps,
                request_id=request_id,
                emit=emit,
            )
            steps += result.steps
            confidence = result.confidence or Confidence(
                score=0.0, failed_signal="no_check", passed=False
            )
            await send("confidence", confidence.model_dump(mode="json"))
            if result.answer is not None and (best is None or confidence.score > _score(best)):
                best = result.model_copy(update={"confidence": confidence})
            usage = Usage(
                cost_usd_est=sum(s.cost_usd_est for s in steps),
                ms=self._elapsed_ms(start),
                steps=len(steps),
                plans=len(plans),
            )
            tried = frozenset(e["failed_signal"] for e in escalations if e["failed_signal"])
            decision = self.controller.decide(
                confidence, profile, app, plan, usage, tried, has_answer=best is not None
            )
            if not isinstance(decision, Replan):
                break
            escalation = {
                "from_plan": len(plans) - 1,
                "to_plan": len(plans),
                "failed_signal": confidence.failed_signal,
                "score": confidence.score,  # the score that triggered it (T-06.07 tuning)
                "reason": decision.reason,
            }
            escalations.append(escalation)
            await send("escalate", escalation)
            plan = decision.plan

        trace = Trace(
            app=app_used,
            normalized=normalized,
            profile=profile,
            plans=plans,
            steps=steps,
            escalations=escalations,
            stop={"kind": decision.kind, "reason": decision.reason},
            totals=Totals(
                cost_usd_est=sum(s.cost_usd_est for s in steps),
                ms=round(self._elapsed_ms(start), 2),
                tokens={
                    "in": sum(s.tokens_in for s in steps),
                    "out": sum(s.tokens_out for s in steps),
                },
            ),
            cache=lookup.trace if lookup else None,
        )
        if best is None or best.answer is None:
            errors = "; ".join(s.error for s in steps if s.error) or "no answer"
            await self._save(request_id, normalized, None, trace)
            await send("error", {"request_id": request_id, "detail": errors})
            raise PipelineError(f"no model produced an answer: {errors}", request_id)

        score = _score(best)
        best_conf = best.confidence
        low = isinstance(decision, BudgetStop) or (best_conf is not None and not best_conf.passed)
        response = InferResponse(
            request_id=request_id,
            answer=best.answer,
            confidence=score,
            low_confidence=low,
            sources=_sources(best.steps, best.answer),
            trace=trace,
        )
        if self.cache is not None and lookup is not None and lookup.vector is not None:
            not_stored = await self.cache.store(normalized, lookup, response, profile, plans)
            trace.cache = {**lookup.trace, "stored": not_stored is None}
            if not_stored:
                trace.cache["not_stored"] = not_stored
        await self._save(request_id, normalized, response, trace)
        await send("final", response.model_dump(mode="json"))
        return response

    async def _cache_hit(
        self,
        lookup: Lookup,
        normalized: NormalizedRequest,
        app: AppProfile,
        app_used: AppUsed,
        request_id: str,
        start: float,
        send,
        steps: list[StepResult],
    ) -> InferResponse:
        """Answer from the semantic cache: no estimator, planner or model call.
        The profile shown is the keyword rules' (free), so the trace stays complete."""
        assert lookup.answer is not None
        trace = Trace(
            app=app_used,
            normalized=normalized,
            profile=apply_app_profile(rules_profile(normalized, self._config), app),
            plans=[],
            steps=steps,
            stop={"kind": "stop", "reason": "cache hit"},
            totals=Totals(
                cost_usd_est=sum(s.cost_usd_est for s in steps),
                ms=round(self._elapsed_ms(start), 2),
                tokens={
                    "in": sum(s.tokens_in for s in steps),
                    "out": sum(s.tokens_out for s in steps),
                },
            ),
            cache=lookup.trace,
        )
        response = InferResponse(
            request_id=request_id,
            answer=lookup.answer,
            confidence=lookup.confidence,
            low_confidence=False,  # only answers that passed their check are stored
            sources=lookup.sources or [],
            trace=trace,
        )
        await self._save(request_id, normalized, response, trace)
        await send("final", response.model_dump(mode="json"))
        return response

    async def _save(
        self,
        request_id: str,
        req: NormalizedRequest,
        response: InferResponse | None,
        trace: Trace,
    ) -> None:
        """Save the trace. A DB failure is logged, never fails the answer."""
        if self._db is None:
            log.warning("no database configured; trace %s not saved", request_id)
            return
        status = "error"
        if response is not None:
            status = "budget_stop" if response.low_confidence else "ok"
        try:
            await save_request(
                self._db,
                request_id=request_id,
                app_id=req.app_id,
                input_text=req.text,
                input_types=req.input_types,
                answer=response.answer if response else None,
                confidence=response.confidence if response else None,
                low_confidence=response.low_confidence if response else None,
                status=status,
                trace=trace,
            )
        except Exception:  # DB down must not lose the user's answer
            log.exception("could not save trace %s", request_id)


def _sources(steps: list[StepResult], answer: str) -> list[dict]:
    """Doc sections and web results the answer was written from, numbered as cited
    ([1], [2]). `cited` = the answer refers to it, so the UI can show only those.
    The parent text the model read stays in the trace, not here."""
    cited = cited_numbers(answer)
    return [
        {**{k: v for k, v in src.items() if k != "text"}, "cited": src["n"] in cited}
        for src in numbered_sources(s.output for s in steps if s.type in EVIDENCE_STEPS)
    ]


def _score(result: ExecutionResult) -> float:
    return result.confidence.score if result.confidence else 0.0
