"""Config: one YAML file (models, prices, thresholds, budgets, limits, apps).

Loaded once at startup and validated with Pydantic. A bad file raises
`ConfigError` naming the bad field, so the app fails fast instead of mid-request.
Secrets come from env vars / .env via `Secrets`, never from the YAML.
"""

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "neuroroute.yaml"

Tier = Literal["small", "medium", "large"]
Risk = Literal["low", "high"]


class _Strict(BaseModel):
    # Unknown keys are errors (catches typos); objects are read-only; no inf/NaN
    # numbers; strings are trimmed and must not be blank.
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        allow_inf_nan=False,
        str_strip_whitespace=True,
        str_min_length=1,
    )


Provider = Literal["gemini", "groq", "openrouter", "nvidia_nim", "cloudflare"]


class Backup(_Strict):
    """The same model on another provider, tried in order when the one before
    fails (timeout, 429, error) (T-05.04). Priced as the main model (shadow cost)."""

    provider: Provider
    id: str  # the model's id at that provider (e.g. OpenRouter's own name)


class ModelSpec(_Strict):
    id: str
    provider: Provider
    tier: Tier
    skill: Literal["general", "code", "vision"]
    family: str
    price_in_per_1m: float = Field(ge=0)
    price_out_per_1m: float = Field(ge=0)
    # Gemini 3 thinking level (generationConfig.thinkingConfig.thinkingLevel).
    # None = provider default. Gemini 3 Flash can't switch thinking fully off.
    thinking_level: Literal["minimal", "low", "medium", "high"] | None = None
    backups: list[Backup] = []  # fallback providers, in order (T-05.04)
    # Only used from a `fallbacks` chain: never a tier, second opinion or grader.
    fallback_only: bool = False
    # False = never a second opinion or grader (other_family). For models that
    # always think first (Gemma 4): short-capped grading calls come back empty (D60).
    checker: bool = True
    # Takes image input (vision skill models always do). Only these may be listed
    # in `fallbacks.vision` (D67).
    images: bool = False
    # NVIDIA NIM reasoning models: false = answer without a thinking phase
    # (chat_template_kwargs.enable_thinking). None = the model's default.
    thinking: bool | None = None

    @property
    def takes_images(self) -> bool:
        return self.images or self.skill == "vision"

    @model_validator(mode="after")
    def _backups_differ(self):
        if self.thinking is not None and self.provider != "nvidia_nim":
            raise ValueError(f"{self.id}: `thinking` is only for nvidia_nim models")
        seen = {self.provider}
        for b in self.backups:
            if b.provider in seen:
                raise ValueError(f"backups: provider '{b.provider}' listed twice")
            seen.add(b.provider)
        return self


class EmbeddingSpec(_Strict):
    model: str
    dim: int = Field(gt=0, le=2000)  # pgvector HNSW index limit
    price_in_per_1m: float = Field(ge=0)


class SpeechToTextSpec(_Strict):
    """Audio -> text (T-04.04). Groq bills per audio hour, min 10 s per request."""

    model: str = "whisper-large-v3-turbo"
    price_per_hour: float = Field(default=0.04, ge=0)
    min_billed_s: float = Field(default=10.0, ge=0)


class Thresholds(_Strict):
    low: float = Field(ge=0, le=1)
    high: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self):
        if self.low > self.high:
            raise ValueError("low threshold must not be above high threshold")
        return self


class ComplexityCutoffs(_Strict):
    medium: float = Field(ge=0, le=1)
    large: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _ordered(self):
        if self.medium >= self.large:
            raise ValueError("medium cut-off must be below large cut-off")
        return self


class ClassifierConfig(_Strict):
    """Fine-tuned estimator classifier (SPEC-07, T-07.03). Relative dirs are from backend/."""

    model_dir: str = "models/estimator"


class EstimatorConfig(_Strict):
    # Below this estimator_confidence the request takes the safer (stronger) path,
    # and the LLM judge runs (T-01.07).
    unsure_below: float = Field(ge=0, le=1)
    # null / absent = classifier off (rules + judge only).
    classifier: ClassifierConfig | None = None


class Budget(_Strict):
    max_cost_usd: float = Field(gt=0)
    max_ms: int = Field(gt=0)


class AutoBudget(_Strict):
    easy: Budget
    medium: Budget
    hard: Budget
    high_risk_multiplier: float = Field(ge=1)
    max_steps: int = Field(ge=1)
    # D64: an answer scoring below quality_floor may escalate past the cost/time
    # budget, up to overrun_cap x budget (never past max_steps).
    quality_floor: float = Field(default=0.5, ge=0, le=1)
    overrun_cap: float = Field(default=2.0, ge=1)


class Limits(_Strict):
    text_chars: int = Field(gt=0)
    image_mb: float = Field(gt=0)
    audio_seconds: int = Field(gt=0)
    audio_mb: float = Field(default=25, gt=0)  # Groq free-tier file cap
    document_mb: float = Field(gt=0)
    document_pages: int = Field(gt=0)
    # Uploaded doc text cap: ~30 pages x 2,000 tokens. Bounds embedding calls (D48).
    document_tokens: int = Field(default=60_000, gt=0)
    # Scanned PDF pages sent to vision OCR, one call each (T-04.03).
    ocr_pages: int = Field(default=10, gt=0)


class AppProfile(_Strict):
    name: str
    quality_bar: float = Field(ge=0, le=1)
    cost_cap_usd: float = Field(gt=0)
    latency_target_ms: int = Field(gt=0)
    safety_level: Literal["standard", "child"]
    rate_limit_per_min: int = Field(gt=0)
    timezone: str = "Asia/Kolkata"  # for the clock tool ("what's the date?")
    # Has its own documents in the RAG store: plain questions look there first (D64).
    knowledge_base: bool = False

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, tz: str) -> str:
        from neuroroute.tools.clock import known_timezone  # local: tools import config

        if not known_timezone(tz):
            raise ValueError(f"unknown timezone '{tz}' (use an IANA name like Asia/Kolkata)")
        return tz


class ToolsConfig(_Strict):
    """Built-in tools (SPEC-02). Web search = Tavily (D15)."""

    web_search_max_results: int = Field(default=5, ge=1, le=10)
    web_search_timeout_s: float = Field(default=8.0, gt=0)
    web_search_cost_usd: float = Field(default=0.0, ge=0)  # shadow cost per search (D19)


class RagConfig(_Strict):
    """Retrieval (SPEC-03). Each search side keeps its top `candidates`; RRF merges
    them (score = sum of 1 / (rrf_k + rank)); the best `max_sources` parent sections
    go to the model as numbered sources."""

    candidates: int = Field(default=30, ge=1, le=200)
    rrf_k: int = Field(default=60, ge=1)
    max_sources: int = Field(default=5, ge=1, le=20)
    # Re-ranker (D40): Cohere Rerank main with a short timeout, local ONNX fallback.
    rerank: bool = True
    reranker_model: str = "rerank-v5.0-fast"
    reranker_timeout_s: float = Field(default=2.0, gt=0)
    # Corrective check (CRAG, D42): best re-ranked relevance (0-1) below this = weak
    # retrieval -> one retry with a rewritten query, then web search, else
    # "not in my knowledge".
    # KB lookup (D64): stricter bar for docs nobody asked for.
    lookup_min_relevance: float = Field(default=0.3, ge=0, le=1)
    crag: bool = True
    # Contextual chunk notes at ingestion (T-03.06, D43): small model, cached by hash.
    context_notes: bool = True
    crag_min_relevance: float = Field(default=0.1, ge=0, le=1)


class CacheConfig(_Strict):
    """Semantic cache (T-05.05, D9): same-app pgvector lookup before the estimator."""

    enabled: bool = True
    threshold: float = Field(default=0.95, gt=0, le=1)  # min cosine similarity for a hit
    ttl_hours: float = Field(default=24.0, gt=0)  # older entries are ignored, then deleted
    timeout_s: float = Field(default=2.0, gt=0)  # embed + lookup; slower = miss


class Pacing(_Strict):
    """Requests-per-minute pacing for real API calls (D65)."""

    headroom: float = Field(default=0.9, gt=0, le=1)  # run at 90% of the published limit
    max_wait_s: float = Field(default=10.0, ge=0)  # live calls: wait this long, then 429
    limits: dict[str, int] = {}  # limit_key -> published requests per minute
    # limit_key -> published tokens per minute / per day (Groq: 8K TPM, 200K TPD, D67).
    # A call reserves prompt estimate + max_tokens, then settles to the real count.
    token_limits: dict[str, int] = {}
    daily_token_limits: dict[str, int] = {}
    # False (eval runs): time queued for a slot is left out of latency and budgets.
    count_wait_in_latency: bool = True

    @model_validator(mode="after")
    def _daily_needs_minute(self):
        # the token limiter is built from the per-minute limit; a day-only one is unused
        if extra := sorted(set(self.daily_token_limits) - set(self.token_limits)):
            raise ValueError(f"pacing.daily_token_limits without token_limits: {extra}")
        return self

    def _scaled(self, limits: dict[str, int], key: str) -> int | None:
        v = limits.get(key)
        return None if v is None else max(1, int(v * self.headroom))

    def effective_rpm(self, key: str) -> int | None:
        return self._scaled(self.limits, key)

    def effective_tpm(self, key: str) -> int | None:
        return self._scaled(self.token_limits, key)

    def effective_tpd(self, key: str) -> int | None:
        return self._scaled(self.daily_token_limits, key)


class Calibration(_Strict):
    """Raw confidence -> observed accuracy, fitted on the train split (D64)."""

    fitted_on: str  # eval run name, e.g. "train1"
    points: list[tuple[float, float]] = Field(min_length=1)

    @model_validator(mode="after")
    def _monotone(self):
        xs = [x for x, _ in self.points]
        ys = [y for _, y in self.points]
        if xs != sorted(xs) or ys != sorted(ys):
            raise ValueError("calibration points must rise in both raw score and accuracy")
        if not all(0 <= v <= 1 for v in xs + ys):
            raise ValueError("calibration points must be within 0..1")
        return self


class AppConfig(_Strict):
    models: list[ModelSpec] = Field(min_length=1)
    embedding: EmbeddingSpec
    speech_to_text: SpeechToTextSpec = Field(default_factory=SpeechToTextSpec)
    tiers: dict[Tier, str]
    fallbacks: dict[str, list[str]]
    # A provider that answered 429 is skipped this long (in-process, best effort).
    provider_cooldown_s: float = Field(default=30.0, ge=0)
    # T-06.07 v3: max seconds per attempt when a fallback is still left (None = no cap)
    fallback_attempt_s: float | None = Field(default=None, gt=0)
    thresholds: Thresholds
    complexity_cutoffs: ComplexityCutoffs
    estimator: EstimatorConfig
    auto_budget: AutoBudget
    ladder: list[str] = Field(min_length=1)
    limits: Limits
    tools: ToolsConfig = ToolsConfig()
    rag: RagConfig = RagConfig()
    cache: CacheConfig = CacheConfig()
    apps: dict[str, AppProfile] = Field(min_length=1)
    # Model for short helper calls (estimator judge, same-meaning check, calculator
    # extraction, grounding check, query rewrite, chunk notes). None = small tier.
    # Kept apart from the small tier so a thinking model there can't starve the
    # helpers' tight token caps (D60).
    helper_model: str | None = None
    calibration: Calibration | None = None  # None = raw reliability score (D64)
    pacing: Pacing = Pacing()

    @property
    def helper(self) -> str:
        return self.helper_model or self.tiers["small"]

    @model_validator(mode="after")
    def _references_exist(self):
        ids = [m.id for m in self.models]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate model ids: {sorted(dupes)}")
        missing_tiers = {"small", "medium", "large"} - set(self.tiers)
        if missing_tiers:
            raise ValueError(f"tiers: missing {sorted(missing_tiers)}")
        for tier, model_id in self.tiers.items():
            if model_id not in ids:
                raise ValueError(f"tiers.{tier}: unknown model '{model_id}'")
            if self.model(model_id).fallback_only:
                raise ValueError(f"tiers.{tier}: '{model_id}' is fallback_only")
        if self.helper_model is not None:
            if self.helper_model not in ids:
                raise ValueError(f"helper_model: unknown model '{self.helper_model}'")
            if self.model(self.helper_model).fallback_only:
                raise ValueError(f"helper_model: '{self.helper_model}' is fallback_only")
        for role, chain in self.fallbacks.items():
            for model_id in chain:
                if model_id not in ids:
                    raise ValueError(f"fallbacks.{role}: unknown model '{model_id}'")
                if role == "vision" and not self.model(model_id).takes_images:
                    raise ValueError(f"fallbacks.vision: '{model_id}' does not take images")
        return self

    def model(self, model_id: str) -> ModelSpec:
        for m in self.models:
            if m.id == model_id:
                return m
        raise KeyError(f"unknown model '{model_id}'")


class ConfigError(Exception):
    """Config file missing, not YAML, or invalid. Message names the bad field."""


def load_config(path: Path | str | None = None) -> AppConfig:
    """Read and validate the YAML. Path: arg, else $NEUROROUTE_CONFIG, else default."""
    path = Path(path or os.environ.get("NEUROROUTE_CONFIG") or DEFAULT_CONFIG_PATH)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"cannot read config {path}: {e}") from e
    except yaml.YAMLError as e:
        raise ConfigError(f"config {path} is not valid YAML: {e}") from e
    try:
        return AppConfig.model_validate(raw or {})
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}"
            for err in e.errors()
        )
        raise ConfigError(f"invalid config {path}: {problems}") from e


class Secrets(BaseSettings):
    """API keys, DB URL and per-deploy settings from env vars (or .env). All optional here;
    the code that needs a key checks for it when it builds that client."""

    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    nvidia_api_key: SecretStr | None = None
    cloudflare_api_token: SecretStr | None = None
    cloudflare_account_id: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    hf_token: SecretStr | None = None
    cohere_api_key: SecretStr | None = None
    database_url: SecretStr | None = None
    # Not a secret, but set per deploy: comma-separated browser origins allowed by CORS.
    cors_origins: str = ""

    @field_validator(
        "gemini_api_key",
        "groq_api_key",
        "openrouter_api_key",
        "nvidia_api_key",
        "cloudflare_api_token",
        "cloudflare_account_id",
        "tavily_api_key",
        "hf_token",
        "cohere_api_key",
        "database_url",
        mode="before",
    )
    @classmethod
    def _trim(cls, v):
        # Pasted keys often carry a space or newline; blank means "not set".
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    def cors_origin_list(self) -> list[str]:
        """Origins from CORS_ORIGINS; local Vite dev server if unset.
        A trailing "/" is dropped: browsers send the Origin header without one."""
        given = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        return given or ["http://localhost:5173", "http://127.0.0.1:5173"]
