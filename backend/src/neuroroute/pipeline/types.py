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


class DocumentIn(_Model):
    """An uploaded document: base64 bytes + file name (the extension picks the
    reader: .pdf / .docx / .txt / .md; the bytes must match it)."""

    data: str
    filename: str = Field(min_length=1, max_length=255)


class InferRequest(_Model):
    """Body of POST /v1/infer. At least one content input. `image` = base64
    JPEG/PNG/WebP (a `data:image/...;base64,` prefix is allowed)."""

    # Set from the API key (T-05.02). If sent, it must match the key's app.
    app_id: str | None = None
    text: str | None = None
    image: str | None = None
    audio: Any = None
    document: DocumentIn | None = None
    code: Any = None
    budget: BudgetIn | None = None


# --- [1] Normalizer output ---------------------------------------------------


ImageKind = Literal["photo", "screenshot", "diagram"]


class ImageMeta(_Model):
    """What the image cleaner did (shown in the trace; never the pixels)."""

    kind: ImageKind  # cheap guess, no model call
    format_in: str  # JPEG / PNG / WEBP, read from the bytes
    mime_type: str  # what the model receives
    bytes_in: int
    bytes_out: int
    size_in: tuple[int, int]  # (width, height) px
    size_out: tuple[int, int]
    exif_removed: bool  # True if the upload carried EXIF (it is always dropped)


class DocMeta(_Model):
    """What the document cleaner found (shown in the trace; never the text)."""

    filename: str
    type: Literal["pdf", "docx", "txt", "md"]
    bytes: int
    pages: int | None  # PDF only
    is_scanned: bool  # PDF: most pages have no text layer
    doc_tokens: int  # tokens of the extracted text (o200k_base)
    has_pii: bool  # something in the text was masked


class AudioMeta(_Model):
    """What the audio cleaner + speech-to-text did (shown in the trace)."""

    source_format: str  # what ffmpeg read (wav, mp3, ogg...)
    duration_s: float
    transcript: str  # PII-masked
    audio_lang: str | None  # ISO 639-1 from the STT provider, if it said


class NormalizedRequest(_Model):
    app_id: str
    text: str
    input_types: list[str] = ["text"]
    length: int  # characters after cleanup, before masking
    lang: str = "und"  # ISO 639-1 code, "und" = undetermined
    has_pii: bool = False  # True if anything was masked
    has_image: bool = False
    image: ImageMeta | None = None
    # Cleaned image bytes for the vision node. Never dumped (trace, SSE, DB).
    image_data: bytes | None = Field(default=None, exclude=True, repr=False)
    has_audio: bool = False
    audio: AudioMeta | None = None
    has_doc: bool = False
    document: DocMeta | None = None
    # Cleaned (PII-masked) document for doc_read: a document_input.CleanDocument
    # (whole text + parsed sections). Never dumped.
    doc_content: Any = Field(default=None, exclude=True, repr=False)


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
    # App has a knowledge base and this is a plain question: look in it first and
    # use the docs only if relevant (optional retrieve, D64).
    kb_lookup: bool = False
    # Maths word problem: every fact is in the question, so no KB lookup (D69).
    self_contained: bool = False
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
    tool: ToolNeed | None = None  # for tool nodes: which built-in tool
    deps: list[str] = []  # ids of nodes that must finish first
    # retrieve only: a KB lookup (D64). Weak docs are dropped quietly (no retry,
    # no web search, no "not in my knowledge"), so the model answers normally.
    optional: bool = False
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


# A step is a plan node, or one before any plan ran: "judge" (the estimator's LLM
# judge), "stt" (speech-to-text) or "cache" (the semantic-cache lookup's embedding).
StepType = NodeType | Literal["judge", "stt", "cache"]


class StepResult(_Model):
    """What one node did: its output plus exact tokens / shadow cost / time."""

    plan_index: int = 0  # which plan (0 = first, 1 = first escalation...; -1 = before planning)
    node_id: str
    type: StepType
    output: Any = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_est: float = 0.0  # shadow cost (D19), never a real bill
    ms: float = 0.0
    provider: str | None = None
    model_id: str | None = None
    logprob_avg: float | None = None  # mean token log-prob, when the provider gives it
    error: str | None = None
    # providers skipped before one answered (T-05.04): {model_id, provider, reason, detail}
    fallbacks: list[dict[str, Any]] = []


# --- [5] Confidence output ---------------------------------------------------


RELIABILITY_NOTE = "reliability score 0-1, not a probability (not yet calibrated)"

SignalName = Literal["agreement", "verifier", "tool_agreement", "grounding", "logprobs", "prior"]


class Confidence(_Model):
    """Reliability score 0-1. Not a probability until calibrated (SPEC-06)."""

    kind: Literal["reliability_score"] = "reliability_score"
    score: float = Field(ge=0, le=1)
    signals: dict[str, float] = {}  # signal name -> 0-1 value, only signals that ran
    failed_signal: str | None = None  # worst failing signal as a problem, e.g. "disagreement"
    threshold: float = Field(default=0.0, ge=0, le=1)  # pass mark for this risk + app
    passed: bool = True  # score >= threshold
    details: dict[str, Any] = {}  # second-opinion model/answer, compare method, skip reason
    note: str = RELIABILITY_NOTE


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
    plans: int = 0  # plans tried so far (first plan + escalations)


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


class AppUsed(_Model):
    """The app profile this request ran under (T-05.01)."""

    app_id: str
    name: str
    quality_bar: float
    cost_cap_usd: float
    latency_target_ms: int
    safety_level: str


class Trace(_Model):
    app: AppUsed | None = None  # None only in traces saved before T-05.01
    normalized: NormalizedRequest  # masked text + flags (lang, length, has_pii)
    profile: TaskProfile
    plans: list[Plan]
    steps: list[StepResult]
    escalations: list[dict[str, Any]] = []
    stop: dict[str, str] = {}  # final decision: {"kind": stop|budget_stop, "reason": ...}
    totals: Totals
    # Semantic cache (T-05.05); None = cache off. {hit, similarity, threshold,
    # original_request_id, cached_at} or {hit: false, skipped: reason}; after a miss
    # also `stored` (bool) and, if not stored, `not_stored` (reason).
    cache: dict[str, Any] | None = None


class InferResponse(_Model):
    request_id: str
    answer: str
    confidence: float = Field(description=RELIABILITY_NOTE)
    confidence_note: str = RELIABILITY_NOTE
    low_confidence: bool = Field(description="True if the score is below the pass mark")
    sources: list[dict[str, Any]] = Field(
        default=[],
        description="Doc sections and web results the answer may cite as [n]: n, kind "
        "(doc|web), title, url, snippet, cited; docs also section, source, chunk_id",
    )
    trace: Trace
