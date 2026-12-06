"""Eval runner (T-06.02): NeuroRoute vs fixed baselines over the eval set.

Systems (all in-process, same normalizer + executor, D20):
- `neuroroute`: the normal pipeline (estimator -> planner -> controller loop).
- `fixed_a`: always the large model, one plan, no estimator, no check, no escalation.
- `fixed_b`: same, always the small model.
Fixed plans keep only the input nodes the request needs (doc_read / vision);
no tools, no retrieval (that is Fixed C, T-06.09).

Every successful answer is cached on disk (one JSON file per call, key =
system + item + models + prompt hash), so re-runs are free and a killed run
resumes. Rate limits (429) wait and retry with exponential back-off.
Failed calls are never cached, so the next run tries them again.

Exact match scores number / choice / short items; `open` items stay
unscored (correct = None) until the rubric judge (T-06.03).

CLI (from backend/): uv run python -m neuroroute.evalrun --dry-run
"""

import argparse
import asyncio
import base64
import csv
import hashlib
import json
import re
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from neuroroute.config import AppConfig, Tier
from neuroroute.db.pool import Database
from neuroroute.evalset import REPO_ROOT, EvalItem, load_eval_set
from neuroroute.pipeline.confidence import CHECK_VERSION
from neuroroute.pipeline.normalizer import InputError
from neuroroute.pipeline.pipeline import Pipeline, PipelineError
from neuroroute.pipeline.types import (
    DocumentIn,
    InferRequest,
    Plan,
    PlanBudget,
    PlanNode,
    StepResult,
    TaskProfile,
)
from neuroroute.providers.base import RateLimited
from neuroroute.providers.pacing import track_waits, waited_s

CACHE_DIR = REPO_ROOT / "eval" / "cache"
RESULTS_DIR = REPO_ROOT / "eval" / "results"
SystemName = Literal["neuroroute", "fixed_a", "fixed_b"]
SYSTEMS: tuple[SystemName, ...] = ("neuroroute", "fixed_a", "fixed_b")
FIXED_TIERS: dict[str, Tier] = {"fixed_a": "large", "fixed_b": "small"}


# --- exact match ---------------------------------------------------------------

_NUM = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def _norm(text: str) -> str:
    text = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(text.split())


_FINAL = re.compile(r"final\s+answer\W*([^\n]*)", re.IGNORECASE)
# Same for every system (D64): number items end with a marked line, so a correct
# total followed by a worked breakdown is not scored on the breakdown's last number.
FINAL_LINE = "\n\nEnd your reply with one line: Final answer: <number>"


def _number(text: str) -> float | None:
    """The number on the last 'Final answer' line, else the last number."""
    marked = _FINAL.findall(text)
    if marked:
        got = _first_number(marked[-1])
        if got is not None:
            return got
    return _last_number(text)


def _first_number(text: str) -> float | None:
    found = _NUM.findall(text.replace("$", " ").replace("₹", " "))
    try:
        return float(found[0].replace(",", "").rstrip(".")) if found else None
    except ValueError:
        return None


def _last_number(text: str) -> float | None:
    found = _NUM.findall(text.replace("$", " ").replace("₹", " "))
    if not found:
        return None
    try:
        return float(found[-1].replace(",", "").rstrip("."))
    except ValueError:
        return None


# A last line that is only the letter ("C", "**C**", "Answer: (C)"): models that
# reason first name other letters on the way, so the end decides (D71).
_LAST_LETTER = re.compile(r"\W*(?:(?i:(?:final\s+)?answer)\W*(?:(?i:is)\W*)?)?\(?([A-D])\)?\W*")


def _choice(text: str) -> str | None:
    t = text.strip()
    last = t.splitlines()[-1] if t else ""
    if m := _LAST_LETTER.fullmatch(last):
        return m.group(1)
    m = re.match(r"^\(?([A-D])\)?(?:[.):\s]|$)", t)
    if m:
        return m.group(1)
    m = re.search(r"answer\s*(?:is)?\s*[:\-]?\s*\(?\**([A-D])\b", t, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    letters = set(re.findall(r"\b([A-D])\b", t))
    return letters.pop() if len(letters) == 1 else None


SHORT_MAX_WORDS = 4  # "chip, lunch and chin" is exact; "Tuesday and Thursday, 7 pm..." is not


def exact_match(answer: str | None, gold: str, answer_type: str) -> bool | None:
    """True/False for number, choice and short items; None for open (judge, 06.03).

    number: the number on the last 'Final answer' line (else the last number)
    equals gold (commas, $ ignored).
    choice: the picked letter (A-D) equals gold.
    short: gold, normalised (case, punctuation, spaces), appears in the answer;
    a gold longer than SHORT_MAX_WORDS is a sentence, so None (the judge scores it).
    """
    if answer_type == "open":
        return None
    if not answer or not answer.strip():
        return False
    if answer_type == "number":
        got = _number(answer)
        return got is not None and abs(got - float(gold.replace(",", ""))) < 1e-6
    if answer_type == "choice":
        return _choice(answer) == gold.strip().upper()
    g = _norm(gold)
    if len(g.split()) > SHORT_MAX_WORDS:
        return None  # a full-sentence gold can't appear word for word: judge it (D71)
    return bool(g) and g in _norm(answer)


# --- results -------------------------------------------------------------------


class ItemResult(BaseModel):
    item_id: str
    system: str
    answer: str | None = None
    correct: bool | None = None
    confidence: float | None = None
    cost_usd_est: float = 0.0
    ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    escalations: int = 0
    error: str | None = None
    cached: bool = False
    details: dict[str, Any] = {}


class Answer(BaseModel):
    """What a system returns for one item (before scoring)."""

    answer: str | None
    confidence: float | None = None
    cost_usd_est: float = 0.0
    ms: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    escalations: int = 0
    error: str | None = None
    details: dict[str, Any] = {}


class Retryable(Exception):
    """A rate limit (429) somewhere in the call: wait and try again."""


def _is_rate_limit(text: str) -> bool:
    t = text.lower()
    return "429" in t or "rate limit" in t or "rate_limited" in t


# --- systems -------------------------------------------------------------------


def build_request(item: EvalItem, root: Path = REPO_ROOT) -> InferRequest:
    """Eval item -> /v1/infer body (files read from the repo, sent as base64)."""

    def b64(ref: str) -> str:
        return base64.b64encode((root / ref).read_bytes()).decode()

    inp = item.input
    return InferRequest(
        app_id=item.app_id,
        text=(inp.text or "") + FINAL_LINE if item.answer_type == "number" else inp.text,
        image=b64(inp.image) if inp.image else None,
        audio=b64(inp.audio) if inp.audio else None,
        document=DocumentIn(data=b64(inp.document), filename=Path(inp.document).name)
        if inp.document
        else None,
    )


class System(Protocol):
    name: str

    def models(self) -> list[str]: ...

    async def answer(self, req: InferRequest) -> Answer: ...


def _step_sums(steps: list[StepResult]) -> dict[str, Any]:
    return {
        "cost_usd_est": sum(s.cost_usd_est for s in steps),
        "tokens_in": sum(s.tokens_in for s in steps),
        "tokens_out": sum(s.tokens_out for s in steps),
    }


def _by_type(steps: list[StepResult]) -> dict[str, dict[str, float]]:
    """Cost and time per step type (generate, check, retrieve...) to see overheads."""
    out: dict[str, dict[str, float]] = {}
    for s in steps:
        d = out.setdefault(s.type, {"cost_usd_est": 0.0, "ms": 0.0})
        d["cost_usd_est"] = round(d["cost_usd_est"] + s.cost_usd_est, 10)
        d["ms"] = round(d["ms"] + (s.ms or 0.0), 1)
    return out


class NeuroRouteSystem:
    name = "neuroroute"

    def __init__(self, pipeline: Pipeline, config: AppConfig):
        self._pipeline, self._config = pipeline, config

    def models(self) -> list[str]:
        """Cache identity: every model id plus the routing settings that change an
        answer (tiers, pass marks, cut-offs, budgets, ladder; helper + check rules
        since D84). Before T-06.07 v2 only model ids counted, so a budget or tier
        change re-used stale answers."""
        c = self._config
        routing = json.dumps(
            {
                "tiers": c.tiers,
                "thresholds": c.thresholds.model_dump(),
                "cutoffs": c.complexity_cutoffs.model_dump(),
                "auto_budget": c.auto_budget.model_dump(),
                "ladder": c.ladder,
                # D84: the check's helper and 2nd-opinion rules change cost and scores
                "helper": [c.helper, *c.fallbacks.get("helper", [])],
                "check": CHECK_VERSION,
            },
            sort_keys=True,
            default=str,
        )
        return sorted(m.id for m in c.models) + [f"routing:{routing}"]

    async def answer(self, req: InferRequest) -> Answer:
        t0 = time.perf_counter()
        try:
            res = await self._pipeline.run(req)
        except RateLimited as e:
            raise Retryable(str(e)) from e
        except PipelineError as e:
            if _is_rate_limit(str(e)):
                raise Retryable(str(e)) from e
            return Answer(answer=None, error=str(e)[:500], ms=(time.perf_counter() - t0) * 1000)
        tr = res.trace
        gens = [s for s in tr.steps if s.type == "generate" and s.error is None]
        return Answer(
            answer=res.answer,
            confidence=res.confidence,
            cost_usd_est=tr.totals.cost_usd_est,
            ms=tr.totals.ms,
            tokens_in=tr.totals.tokens["in"],
            tokens_out=tr.totals.tokens["out"],
            escalations=len(tr.escalations),
            details={
                "request_id": res.request_id,
                "low_confidence": res.low_confidence,
                "task": tr.profile.task,
                "risk": tr.profile.risk,
                "complexity": tr.profile.complexity_score,
                "tiers": [n.tier for p in tr.plans for n in p.nodes if n.type == "generate"],
                "model": gens[-1].model_id if gens else None,
                "stop": tr.stop,
                # first plan's confidence; None if no escalation (then it's `confidence`)
                "first_score": tr.escalations[0].get("score") if tr.escalations else None,
                "step_costs": _by_type(tr.steps),
            },
        )


class FixedSystem:
    """Always one tier: a forced plan through the same executor, no controller."""

    def __init__(self, name: str, tier: Tier, pipeline: Pipeline, config: AppConfig):
        self.name, self.tier = name, tier
        self._pipeline, self._config = pipeline, config

    def models(self) -> list[str]:
        return [self._config.tiers[self.tier]]

    def plan(self, has_doc: bool, has_image: bool) -> Plan:
        inputs = []
        if has_doc:
            inputs.append(PlanNode(id="doc_read", type="doc_read", reason="fixed: document"))
        if has_image:
            inputs.append(PlanNode(id="vision", type="vision", reason="fixed: image"))
        gen = PlanNode(
            id="generate",
            type="generate",
            tier=self.tier,
            deps=[n.id for n in inputs],
            reason=f"{self.name}: always {self.tier}",
        )
        big = self._config.auto_budget.hard
        return Plan(
            nodes=[*inputs, gen],
            budget=PlanBudget(max_cost_usd=big.max_cost_usd, max_ms=big.max_ms, max_steps=1),
            reasons=[f"{self.name}: fixed plan"],
        )

    async def answer(self, req: InferRequest) -> Answer:
        t0 = time.perf_counter()
        track_waits()
        p = self._pipeline
        heard, pre = (None, []) if req.audio is None else await p._hear(req.audio)
        normalized = await asyncio.to_thread(p.normalizer.normalize, req, heard)
        profile = TaskProfile(needs_doc=normalized.has_doc, needs_vision=normalized.has_image)
        plan = self.plan(normalized.has_doc, normalized.has_image)
        app = self._config.apps[normalized.app_id]
        try:
            result = await p.executor.run(
                plan, normalized, profile, app, request_id=f"eval-{uuid.uuid4()}"
            )
        except RateLimited as e:
            raise Retryable(str(e)) from e
        errors = "; ".join(s.error for s in result.steps if s.error)
        if result.answer is None and _is_rate_limit(errors):
            raise Retryable(errors)
        gens = [s for s in result.steps if s.type == "generate"]
        return Answer(
            answer=result.answer,
            error=errors[:500] or None if result.answer is None else None,
            ms=(time.perf_counter() - t0 - waited_s()) * 1000,  # pacing queue left out (D65)
            **_step_sums([*pre, *result.steps]),
            details={
                "tiers": [self.tier],
                "model": gens[-1].model_id if gens else None,
            },
        )


def make_systems(names: Iterable[str], pipeline: Pipeline, config: AppConfig) -> list[System]:
    out: list[System] = []
    for n in names:
        if n == "neuroroute":
            out.append(NeuroRouteSystem(pipeline, config))
        elif n in FIXED_TIERS:
            out.append(FixedSystem(n, FIXED_TIERS[n], pipeline, config))
        else:
            raise ValueError(f"unknown system {n!r} (known: {', '.join(SYSTEMS)})")
    return out


# --- disk cache ----------------------------------------------------------------


class DiskCache:
    """One JSON file per (system, item, models, prompt hash). Writes are atomic
    (temp file + rename), so a kill mid-write never leaves a broken entry."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def key(self, system: System, item: EvalItem) -> str:
        prompt = hashlib.sha256(item.input.model_dump_json().encode()).hexdigest()[:16]
        models = hashlib.sha256("|".join(system.models()).encode()).hexdigest()[:12]
        return f"{system.name}/{item.id}-{models}-{prompt}"

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str, model: type[BaseModel] = None):  # type: ignore[assignment]
        """Cached `model` (default Answer) or None (missing / corrupt file)."""
        p = self._path(key)
        try:
            return (model or Answer).model_validate_json(p.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except ValueError:  # corrupt / partial file: treat as a miss
            return None

    def put(self, key: str, ans: BaseModel) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(ans.model_dump_json(), encoding="utf-8")
        tmp.replace(p)


# --- runner --------------------------------------------------------------------


Sleep = Callable[[float], Awaitable[None]]


class JudgeError(Exception):
    """The judge's reply could not be used (bad JSON, provider error)."""


class Judge(Protocol):
    async def grade(self, item: EvalItem, answer: str, answer_model: str | None) -> Any: ...


class Runner:
    def __init__(
        self,
        systems: list[System],
        cache: DiskCache,
        *,
        root: Path = REPO_ROOT,
        batch_size: int = 5,
        concurrency: int = 2,
        max_retries: int = 5,
        base_delay_s: float = 5.0,
        max_delay_s: float = 120.0,
        sleep: Sleep = asyncio.sleep,
        judge: "Judge | None" = None,
        progress: Callable[[ItemResult], None] | None = None,
    ):
        if batch_size < 1 or concurrency < 1 or max_retries < 0:
            raise ValueError("batch_size and concurrency must be >= 1, max_retries >= 0")
        self.systems, self.cache, self.root = systems, cache, root
        self.batch_size, self.max_retries = batch_size, max_retries
        self.base_delay_s, self.max_delay_s = base_delay_s, max_delay_s
        self._sem = asyncio.Semaphore(concurrency)
        self._sleep, self._progress = sleep, progress
        self.judge = judge

    async def run(self, items: list[EvalItem]) -> list[ItemResult]:
        """Every (item, system) once, in batches of `batch_size` items."""
        results: list[ItemResult] = []
        for i in range(0, len(items), self.batch_size):
            batch = items[i : i + self.batch_size]
            jobs = [self._one(item, s) for item in batch for s in self.systems]
            results += await asyncio.gather(*jobs)
        return results

    async def _one(self, item: EvalItem, system: System) -> ItemResult:
        key = self.cache.key(system, item)
        ans = self.cache.get(key)
        cached = ans is not None
        if ans is None:
            async with self._sem:
                ans = await self._call(item, system)
            if ans.error is None:
                self.cache.put(key, ans)
        res = ItemResult(
            item_id=item.id,
            system=system.name,
            correct=exact_match(ans.answer, item.gold, item.answer_type)
            if ans.error is None
            else False,
            cached=cached,
            **ans.model_dump(),
        )
        # open items, and short items with a sentence gold (D71)
        if res.correct is None and ans.error is None and self.judge is not None:
            await self._grade(item, res)
        if self._progress:
            self._progress(res)
        return res

    async def _grade(self, item: EvalItem, res: ItemResult) -> None:
        """Rubric judge for open items (T-06.03). Judge cost is kept apart from
        the system's cost (it is eval overhead, not serving cost)."""
        failed_once = False
        for attempt in range(self.max_retries + 2):  # +1: the one judge-error retry
            try:
                async with self._sem:
                    v = await self.judge.grade(item, res.answer or "", res.details.get("model"))
                break
            except Retryable as e:
                if attempt == self.max_retries:
                    res.details = {**res.details, "judge_error": f"rate limited: {e}"[:300]}
                    return
                await self._sleep(min(self.base_delay_s * 2**attempt, self.max_delay_s))
            except JudgeError as e:
                if not failed_once:  # one retry: a flaky call left items unscored (D71)
                    failed_once = True
                    continue
                res.details = {**res.details, "judge_error": str(e)[:300]}
                return
        else:  # retries used up (mixed 429s + a judge error): leave unscored
            res.details = {**res.details, "judge_error": "judge retries exhausted"}
            return
        res.correct = v.score == 1
        res.details = {**res.details, "judge": v.model_dump()}

    async def _call(self, item: EvalItem, system: System) -> Answer:
        try:
            req = build_request(item, self.root)
        except OSError as e:
            return Answer(answer=None, error=f"input file: {e}"[:500])
        for attempt in range(self.max_retries + 1):
            try:
                return await system.answer(req)
            except Retryable as e:
                if attempt == self.max_retries:
                    return Answer(answer=None, error=f"rate limited after retries: {e}"[:500])
                await self._sleep(min(self.base_delay_s * 2**attempt, self.max_delay_s))
            except InputError as e:
                return Answer(answer=None, error=f"input rejected: {e}"[:500])
        raise AssertionError("unreachable")


# --- outputs -------------------------------------------------------------------


def summarize(results: list[ItemResult]) -> dict[str, dict[str, Any]]:
    """Per-system metrics (accuracy on scored rows, cost, p50/p95, escalation rate)."""
    from neuroroute.evalmetrics import by_system

    return by_system(results)


_CSV_FIELDS = [
    "item_id", "system", "correct", "confidence", "cost_usd_est", "ms",
    "tokens_in", "tokens_out", "escalations", "error", "cached", "answer",
]  # fmt: skip


def export(
    results: list[ItemResult],
    meta: dict[str, Any],
    out_dir: Path,
    name: str,
    task_of: dict[str, str] | None = None,
) -> Path:
    """Write <name>.json (meta + summary + report + results) and <name>.csv."""
    from neuroroute.evalmetrics import report

    out_dir.mkdir(parents=True, exist_ok=True)
    js = out_dir / f"{name}.json"
    js.write_text(
        json.dumps(
            {
                **meta,
                "summary": summarize(results),
                "report": report(results, task_of or {}),
                "results": [r.model_dump() for r in results],
            },
            indent=1,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=_CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        for r in results:
            w.writerow(r.model_dump())
    return js


async def save_run(
    db: Database, name: str, split: str, systems: list[str], results: list[ItemResult],
    config: dict[str, Any],
) -> str | None:  # fmt: skip
    """Insert eval_runs + one eval_results row per (item, system). None if DB is down."""
    if db.pool is None:
        await db.open()
    if db.pool is None:
        return None
    async with db.pool.acquire() as conn, conn.transaction():
        run_id = await conn.fetchval(
            "INSERT INTO eval_runs (name, split, systems, config, summary, finished_at) "
            "VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, now()) RETURNING id",
            name, split, systems, json.dumps(config), json.dumps(summarize(results)),
        )  # fmt: skip
        await conn.executemany(
            "INSERT INTO eval_results (run_id, item_id, system, correct, confidence, "
            "cost_usd_est, ms, tokens_in, tokens_out, escalations, answer, details) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::jsonb)",
            [
                (
                    run_id,
                    r.item_id,
                    r.system,
                    r.correct,
                    r.confidence,
                    r.cost_usd_est,
                    round(r.ms),
                    r.tokens_in,
                    r.tokens_out,
                    r.escalations,
                    r.answer,
                    json.dumps({**r.details, "error": r.error, "cached": r.cached}),
                )  # fmt: skip
                for r in results
            ],
        )
    return str(run_id)


# --- CLI -----------------------------------------------------------------------


def select(items: list[EvalItem], split: str, limit: int | None) -> list[EvalItem]:
    chosen = items if split == "all" else [i for i in items if i.split == split]
    return chosen[:limit] if limit else chosen


def missing_kb(chunk_counts: dict[str, int], config: AppConfig) -> list[str]:
    """Apps that should have a knowledge base but have no chunks in the DB."""
    return sorted(
        app_id
        for app_id, app in config.apps.items()
        if app.knowledge_base and chunk_counts.get(app_id, 0) == 0
    )


async def _chunk_counts(db: Database) -> dict[str, int]:
    rows = await db.pool.fetch("SELECT app_id, count(*) AS n FROM chunks GROUP BY app_id")
    return {r["app_id"]: int(r["n"]) for r in rows}


async def amain(argv: list[str] | None = None) -> int:
    from neuroroute.config import Secrets, load_config
    from neuroroute.providers.registry import build_registry, fake_registry

    ap = argparse.ArgumentParser(prog="neuroroute.evalrun")
    ap.add_argument("--systems", default=",".join(SYSTEMS))
    ap.add_argument("--split", choices=["train", "test", "all"], default="test")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--name", default=None)
    ap.add_argument("--batch", type=int, default=5)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--dry-run", action="store_true", help="fake models, no DB, no quota")
    ap.add_argument("--no-db", action="store_true", help="dry runs only (real runs need RAG)")
    ap.add_argument("--no-judge", action="store_true", help="leave open items unscored")
    ap.add_argument(
        "--set",
        type=Path,
        default=None,
        help="items file (default: eval set), e.g. training/data/extra_items_v1.jsonl",
    )
    ap.add_argument("--risk", choices=["low", "high"], default=None, help="only items of this risk")
    ap.add_argument("--tier-model", action="append", default=[],
                    help="stand-in for a tier whose model is out of quota, e.g. "
                    "medium=qwen/qwen3.8-27b (D77/D79); repeatable")  # fmt: skip
    a = ap.parse_args(argv)

    config = load_config()
    if a.tier_model:
        from neuroroute.labels import parse_tier_model, with_tier_model

        for spec in a.tier_model:
            config = with_tier_model(config, *parse_tier_model(spec))
    # the semantic cache would let one system answer from another's run
    config = config.model_copy(update={"cache": config.cache.model_copy(update={"enabled": False})})
    # D65: queue for a per-minute slot instead of falling back, and leave queue
    # time out of latency / time budgets (it only exists because items run back to back)
    pacing = config.pacing.model_copy(update={"max_wait_s": 600.0, "count_wait_in_latency": False})
    config = config.model_copy(update={"pacing": pacing})
    name = a.name or ("dry-run" if a.dry_run else time.strftime("run-%Y%m%d-%H%M%S"))
    db = None
    if a.dry_run:
        registry = fake_registry(config)
        cache_dir = CACHE_DIR / "dry-run"
    else:
        secrets = Secrets()
        registry = build_registry(config, secrets)
        # D64: run #1 ran without the DB, so NeuroRoute could not retrieve and lost
        # every knowledge-base question. A real run must have the DB and the KB.
        if a.no_db or not secrets.database_url:
            print("a real run needs the database (RAG); start it or use --dry-run",
                  file=sys.stderr)  # fmt: skip
            return 2
        db = Database(secrets.database_url.get_secret_value())
        await db.open()
        if missing := missing_kb(await _chunk_counts(db), config):
            print(f"knowledge base not loaded for: {', '.join(missing)}; run "
                  "`uv run python -m neuroroute.rag.ingest --all`", file=sys.stderr)  # fmt: skip
            await db.close()
            return 2
        cache_dir = CACHE_DIR
    pipeline = Pipeline(config, registry, db)
    systems = make_systems(a.systems.split(","), pipeline, config)
    pool = load_eval_set(a.set) if a.set else load_eval_set()
    if a.risk:
        pool = [i for i in pool if i.risk == a.risk]
    items = select(pool, a.split, a.limit)
    judge = None
    if not a.no_judge:
        from neuroroute.evaljudge import RubricJudge

        judge = RubricJudge(config, registry, DiskCache(cache_dir))

    def progress(r: ItemResult) -> None:
        mark = {True: "ok", False: "x", None: "-"}[r.correct]
        print(f"{r.system:<10} {r.item_id:<14} {mark:<2} {'cached' if r.cached else ''}"
              f"{(' ' + r.error[:80]) if r.error else ''}")  # fmt: skip

    runner = Runner(
        systems, DiskCache(cache_dir), batch_size=a.batch, concurrency=a.concurrency,
        judge=judge, progress=progress,
    )  # fmt: skip
    results = await runner.run(items)
    meta = {
        "name": name,
        "split": a.split,
        "dry_run": a.dry_run,
        "systems": [s.name for s in systems],
        "tiers": dict(config.tiers),
        "calibration": config.calibration.fitted_on if config.calibration else None,
    }
    path = export(results, meta, RESULTS_DIR / ("dry-run" if a.dry_run else ""), name,
                  {i.id: i.task for i in items})  # fmt: skip
    if db is not None:
        run_id = await save_run(db, name, a.split, meta["systems"], results, meta)
        print(f"saved run {run_id}" if run_id else "DB down: results only in files")
        await db.close()
    for sys_name, s in summarize(results).items():
        print(f"{sys_name}: {s}")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    # Run the imported module, not this __main__ copy: evaljudge imports
    # neuroroute.evalrun, and its exceptions must be the ones the runner catches.
    from neuroroute import evalrun

    raise SystemExit(asyncio.run(evalrun.amain()))
