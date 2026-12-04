"""[4] Executor: runs a Plan as a LangGraph graph.

The **node registry** maps a node type ("generate", "check"...) to its handler.
Later specs add handlers (retrieve, tool, vision...) without touching this file's
logic. Each run builds a small graph from the plan's nodes and `deps` edges;
nodes with no path between them run in parallel.

Every node becomes a StepResult with tokens, shadow cost, ms, provider and
model. A provider failure inside a node is recorded as the step's `error`
instead of crashing the request (SPEC-05's fallback chain hooks in here).
"""

import operator
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from neuroroute.config import AppConfig, AppProfile
from neuroroute.pipeline.confidence import ConfidenceChecker
from neuroroute.pipeline.models import ModelCall, ask, other_family
from neuroroute.pipeline.types import (
    Confidence,
    ExecutionResult,
    NormalizedRequest,
    Plan,
    PlanNode,
    StepResult,
    TaskProfile,
)
from neuroroute.providers.base import Message, ProviderError
from neuroroute.providers.registry import ProviderRegistry

# Pipeline events (SSE names, SPEC-01). Payload = the same object as in the trace.
EventSink = Callable[[str, dict[str, Any]], Awaitable[None]]

SYSTEM_PROMPT = "You are a helpful assistant. Answer clearly and concisely."
VERIFY_PROMPT = (
    "You are a strict reviewer. Grade the answer to the question for correctness and "
    "safety. Reply in exactly this format:\n"
    "SCORE: <0-10>\nREASON: <one short sentence; say if evidence is missing>"
)
_SCORE = re.compile(r"SCORE:\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


@dataclass
class NodeContext:
    """Everything a handler may read. `steps` = earlier steps of this request."""

    request: NormalizedRequest
    profile: TaskProfile
    app: AppProfile
    config: AppConfig
    registry: ProviderRegistry
    checker: ConfidenceChecker
    outputs: dict[str, Any]  # node id -> output, for nodes finished in this plan
    steps: list[StepResult] = field(default_factory=list)


@dataclass
class NodeOutput:
    """What a handler returns; the executor adds timing and ids."""

    output: Any = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_est: float = 0.0
    provider: str | None = None
    model_id: str | None = None
    logprob_avg: float | None = None

    @classmethod
    def from_calls(cls, output: Any, calls: list[ModelCall]) -> "NodeOutput":
        """Output plus summed tokens / cost of the calls; provider + model of the first."""
        first = calls[0] if calls else None
        return cls(
            output=output,
            tokens_in=sum(c.tokens_in for c in calls),
            tokens_out=sum(c.tokens_out for c in calls),
            cost_usd_est=sum(c.cost_usd_est for c in calls),
            provider=first.provider if first else None,
            model_id=first.model_id if first else None,
            logprob_avg=first.logprob_avg if first and len(calls) == 1 else None,
        )


Handler = Callable[[PlanNode, NodeContext], Awaitable[NodeOutput]]


# --- Handlers ----------------------------------------------------------------


async def generate_handler(node: PlanNode, ctx: NodeContext) -> NodeOutput:
    call = await ask(
        ctx.config,
        ctx.registry,
        ctx.config.tiers[node.tier or "small"],
        [Message("system", SYSTEM_PROMPT), Message("user", ctx.request.text)],
    )
    return NodeOutput.from_calls(call.text, [call])


async def verify_handler(node: PlanNode, ctx: NodeContext) -> NodeOutput:
    """A strong model from the other family grades the answer 0-10 (D8)."""
    answer = _latest_answer(ctx.outputs, node.deps)
    gen = next((s for s in reversed(ctx.steps) if s.type == "generate" and s.model_id), None)
    if answer is None or gen is None:
        raise ProviderError("no answer to verify")
    grader = other_family(ctx.config, gen.model_id, prefer="strongest")
    call = await ask(
        ctx.config,
        ctx.registry,
        grader.id,
        [
            Message("system", VERIFY_PROMPT),
            Message("user", f"Question: {ctx.request.text}\n\nAnswer: {answer}"),
        ],
        max_tokens=200,
        temperature=0.0,
    )
    m = _SCORE.search(call.text)
    score = min(float(m.group(1)), 10.0) / 10 if m else None
    reason = call.text.split("REASON:", 1)[1].strip() if "REASON:" in call.text else ""
    output = {"score": score, "reason": reason[:300]}
    if score is None:
        output["error"] = f"unparseable grade: {call.text[:80]!r}"
    return NodeOutput.from_calls(output, [call])


async def check_handler(node: PlanNode, ctx: NodeContext) -> NodeOutput:
    answer = _latest_answer(ctx.outputs, node.deps)
    if answer is None:
        raise ProviderError("no answer to check")
    confidence, calls = await ctx.checker.check(
        ctx.request.text, answer, ctx.steps, ctx.profile, ctx.app
    )
    return NodeOutput.from_calls(confidence.model_dump(), calls)


def default_handlers() -> dict[str, Handler]:
    """The node registry for SPEC-01. Other specs add their node types."""
    return {"generate": generate_handler, "verify": verify_handler, "check": check_handler}


def _latest_answer(outputs: Mapping[str, Any], node_ids: list[str]) -> str | None:
    for nid in reversed(node_ids):
        if isinstance(outputs.get(nid), str):
            return outputs[nid]
    return None


# --- Executor ----------------------------------------------------------------


def _merge(a: dict, b: dict) -> dict:
    return {**a, **b}


class _State(TypedDict):
    outputs: Annotated[dict[str, Any], _merge]
    steps: Annotated[list[StepResult], operator.add]


class Executor:
    def __init__(
        self,
        config: AppConfig,
        registry: ProviderRegistry,
        checker: ConfidenceChecker,
        handlers: Mapping[str, Handler] | None = None,
    ):
        self._config = config
        self._registry = registry
        self._checker = checker
        self._handlers = dict(handlers if handlers is not None else default_handlers())

    @property
    def node_types(self) -> set[str]:
        """Node types this executor can run (the planner skips the rest)."""
        return set(self._handlers)

    async def run(
        self,
        plan: Plan,
        request: NormalizedRequest,
        profile: TaskProfile,
        app: AppProfile,
        *,
        plan_index: int = 0,
        prior_steps: list[StepResult] | None = None,
        emit: EventSink | None = None,
    ) -> ExecutionResult:
        prior = list(prior_steps or [])

        def make_node(node: PlanNode):
            async def run_node(state: _State) -> dict:
                if emit:
                    await emit("node_start", {"plan_index": plan_index, **node.model_dump()})
                step = await self._run_one(node, state, request, profile, app, plan_index, prior)
                if emit:
                    await emit("node_end", step.model_dump(mode="json"))
                return {"outputs": {node.id: step.output}, "steps": [step]}

            return run_node

        graph = StateGraph(_State)
        has_children = {d for n in plan.nodes for d in n.deps}
        for node in plan.nodes:
            graph.add_node(node.id, make_node(node))
        for node in plan.nodes:
            if not node.deps:
                graph.add_edge(START, node.id)
            elif len(node.deps) == 1:
                graph.add_edge(node.deps[0], node.id)
            else:
                graph.add_edge(node.deps, node.id)  # waits for all deps
            if node.id not in has_children:
                graph.add_edge(node.id, END)
        final = await graph.compile().ainvoke({"outputs": {}, "steps": []})

        steps: list[StepResult] = final["steps"]
        answer = next(
            (s.output for s in reversed(steps) if s.type == "generate" and s.error is None),
            None,
        )
        conf = next((s.output for s in reversed(steps) if s.type == "check" and s.output), None)
        return ExecutionResult(
            answer=answer,
            confidence=Confidence.model_validate(conf) if conf else None,
            steps=steps,
        )

    async def _run_one(
        self,
        node: PlanNode,
        state: _State,
        request: NormalizedRequest,
        profile: TaskProfile,
        app: AppProfile,
        plan_index: int,
        prior: list[StepResult],
    ) -> StepResult:
        ctx = NodeContext(
            request=request,
            profile=profile,
            app=app,
            config=self._config,
            registry=self._registry,
            checker=self._checker,
            outputs=dict(state["outputs"]),
            steps=prior + list(state["steps"]),
        )
        start = time.perf_counter()
        error: str | None = None
        out = NodeOutput()
        handler = self._handlers.get(node.type)
        try:
            if handler is None:
                raise ProviderError(f"no handler for node type '{node.type}'")
            out = await handler(node, ctx)
        except ProviderError as e:
            error = str(e)
        return StepResult(
            plan_index=plan_index,
            node_id=node.id,
            type=node.type,
            output=out.output,
            tokens_in=out.tokens_in,
            tokens_out=out.tokens_out,
            cost_usd_est=out.cost_usd_est,
            ms=round((time.perf_counter() - start) * 1000, 2),
            provider=out.provider,
            model_id=out.model_id,
            logprob_avg=out.logprob_avg,
            error=error,
        )
