"""Data shapes passed between pipeline stages (SPEC-01).

Each stage takes one of these and returns the next one, so stages can be
tested on their own. All are Pydantic models, so they dump straight to JSON
for the API response, the saved trace and (later) SSE events.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from neuroroute.config import Risk, Tier


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- [0] API input -----------------------------------------------------------


class BudgetIn(_Model):
    """Caller's optional budget. Missing fields are filled by Auto mode."""

    max_cost_usd: float | None = Field(default=None, gt=0)
    max_ms: int | None = Field(default=None, gt=0)


class InferRequest(_Model):
    """Body of POST /v1/infer. Only `text` is supported until SPEC-04."""

    app_id: str
    text: str | None = None
    image: Any = None
    audio: Any = None
    document: Any = None
    code: Any = None
    budget: BudgetIn | None = None


# --- [1] Normalizer output ---------------------------------------------------


class NormalizedRequest(_Model):
    app_id: str
    text: str
    input_types: list[str] = ["text"]
    length: int  # characters after cleanup, before masking
    lang: str = "und"  # ISO 639-1 code, "und" = undetermined
    has_pii: bool = False  # True if anything was masked


# --- [2] Estimator output ----------------------------------------------------

Task = Literal["qa", "calc", "summarize", "code", "vision_qa", "doc_qa", "chat"]
Difficulty = Literal["easy", "medium", "hard"]
ToolNeed = Literal["none", "calculator", "web_search", "clock"]


class TaskProfile(_Model):
    """How hard, how risky, what's needed (APPROACH-02 §3 [2], D29)."""

    task: Task = "qa"
    complexity_score: float = Field(default=0.0, ge=0, le=1)
    difficulty: Difficulty = "easy"
    risk: Risk = "low"
    needs_verification: bool = False
    needs_retrieval: bool = False
    needs_vision: bool = False
    needs_audio: bool = False
    needs_doc: bool = False
    needs_code: bool = False
    needs_tool: ToolNeed = "none"
    estimator_confidence: float = Field(default=1.0, ge=0, le=1)
    reasons: list[str] = []


# --- [3] Planner output ------------------------------------------------------

NodeType = Literal["retrieve", "vision", "doc_read", "tool", "generate", "verify", "check"]


class PlanNode(_Model):
    """One box in the plan graph. Only approved node types exist (§2.7)."""

    id: str
    type: NodeType
    tier: Tier | None = None  # for generate / verify
    skill: Literal["general", "code", "vision"] = "general"
    deps: list[str] = []  # ids of nodes that must finish first
    reason: str = ""


class PlanBudget(_Model):
    max_cost_usd: float = Field(gt=0)
    max_ms: int = Field(gt=0)
    max_steps: int = Field(ge=1)


class Plan(_Model):
    nodes: list[PlanNode] = Field(min_length=1)
    budget: PlanBudget
    reasons: list[str] = []


# --- [4] Executor output -----------------------------------------------------


class StepResult(_Model):
    """What one node did: its output plus exact tokens / shadow cost / time."""

    plan_index: int = 0  # which plan (0 = first, 1 = first escalation...)
    node_id: str
    type: NodeType
    output: Any = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_est: float = 0.0  # shadow cost (D19), never a real bill
    ms: float = 0.0
    provider: str | None = None
    model_id: str | None = None
    error: str | None = None


# --- [5] Confidence output ---------------------------------------------------


class Confidence(_Model):
    """Reliability score 0-1. Not a probability until calibrated (SPEC-06)."""

    score: float = Field(ge=0, le=1)
    signals: dict[str, float] = {}
    failed_signal: str | None = None


class ExecutionResult(_Model):
    answer: str | None
    confidence: Confidence | None
    steps: list[StepResult]


# --- [6] Controller output ---------------------------------------------------


class Usage(_Model):
    """What has been spent so far on this request."""

    cost_usd_est: float = 0.0
    ms: float = 0.0
    steps: int = 0


class Stop(_Model):
    kind: Literal["stop"] = "stop"
    reason: str


class Replan(_Model):
    kind: Literal["replan"] = "replan"
    plan: Plan
    reason: str


class BudgetStop(_Model):
    kind: Literal["budget_stop"] = "budget_stop"
    reason: str


Decision = Stop | Replan | BudgetStop


# --- API output --------------------------------------------------------------


class Totals(_Model):
    cost_usd_est: float
    ms: float
    tokens: dict[str, int]  # {"in": ..., "out": ...}


class Trace(_Model):
    normalized: NormalizedRequest  # masked text + flags (lang, length, has_pii)
    profile: TaskProfile
    plans: list[Plan]
    steps: list[StepResult]
    escalations: list[dict[str, Any]] = []
    totals: Totals


class InferResponse(_Model):
    request_id: str
    answer: str
    confidence: float  # reliability score, see Confidence
    low_confidence: bool
    trace: Trace
