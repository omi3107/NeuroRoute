"""Training labels for the fine-tuned estimator (T-07.01, SPEC-07, D2, D23).

Difficulty = the small-model trick: each train item goes small -> medium ->
large (a cascade: a tier runs only if every lower tier was wrong). The first
tier that is right sets the label (easy / medium / hard). No tier right =
"hard", flagged `unsolved`. An error, timeout or unscored answer before the
first right one leaves difficulty unknown (null): we can't tell which tier
was enough, so that head is masked for the row and a later re-run (failed
calls are never cached) can fill it.

Calls go through the eval runner and its disk cache (SPEC-06), so re-runs
are free. Train split only; test items never reach a model or the file.

CLI (from backend/): uv run python -m neuroroute.labels --dry-run
Real run (uses quota): uv run python -m neuroroute.labels
"""

import argparse
import asyncio
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from neuroroute.config import AppConfig
from neuroroute.db.pool import Database
from neuroroute.evalrun import (
    CACHE_DIR,
    FIXED_TIERS,
    DiskCache,
    FixedSystem,
    ItemResult,
    Runner,
    System,
    _chunk_counts,
)
from neuroroute.evalset import REPO_ROOT, EvalItem, load_eval_set, split_for
from neuroroute.pipeline.estimator import rules_profile
from neuroroute.pipeline.pipeline import Pipeline
from neuroroute.pipeline.types import NormalizedRequest, Plan, PlanNode

TIERS = ("small", "medium", "large")
DIFFICULTY = {"small": "easy", "medium": "medium", "large": "hard"}
Outcome = Literal["right", "wrong", "error", "unscored", "missing"]


def outcome(r: ItemResult | None) -> Outcome:
    if r is None:
        return "missing"
    if r.error:
        return "error"
    if r.correct is None:
        return "unscored"
    return "right" if r.correct else "wrong"


@dataclass(frozen=True)
class Difficulty:
    label: str | None
    unsolved: bool = False
    reason: str = ""


def difficulty_for(results: dict[str, ItemResult]) -> Difficulty:
    """Walk the tiers in order; stop at the first right answer or unknown result."""
    for tier in TIERS:
        o = outcome(results.get(tier))
        if o == "right":
            return Difficulty(DIFFICULTY[tier], reason=f"{tier} right")
        if o != "wrong":
            return Difficulty(None, reason=f"{tier}: {o}")
    return Difficulty("hard", unsolved=True, reason="no tier right")


# --- which items get labelled --------------------------------------------------


def excluded_reason(item: EvalItem, split: str = "train") -> str | None:
    """Why an item can't be in the dataset, or None if it can.

    The split is re-derived from the id (not trusted from the field), so a
    hand-edited split can never leak a test item. File inputs are left out:
    the classifier reads text only; rules handle modality (SPEC-07 out of scope)."""
    if item.split != split or split_for(item.id) != split:
        real = split_for(item.id)
        return f"{real if real != split else item.split} split"
    for kind in ("image", "document", "audio"):
        if getattr(item.input, kind):
            return f"{kind} input"
    if not (item.input.text or "").strip():
        return "no text"
    return None


LIVE_TOOLS = ("web_search", "clock")


def live_answer(item: EvalItem) -> bool:
    """The right answer changes over time (fresh web info, the clock): there is no
    fixed gold to grade, so the cascade can't label difficulty. These items still
    teach the other heads (needs_tool, task, risk); difficulty is masked."""
    return item.needs_tool in LIVE_TOOLS


# --- the cascade run -----------------------------------------------------------

PickSystem = Callable[[str, bool], System]  # (tier, needs_retrieval) -> system
MakeRunner = Callable[[list[System]], Runner]


async def label_run(
    items: list[EvalItem], pick: PickSystem, make_runner: MakeRunner, split: str = "train"
) -> dict[str, dict[str, ItemResult]]:
    """item id -> tier -> result, for usable train items only.

    Tier by tier: only items every lower tier got wrong go up (saves quota).
    Knowledge-base items (needs_retrieval) go to a system that retrieves first,
    so their label measures the model, not the missing documents."""
    usable = [i for i in items if excluded_reason(i, split) is None]
    out: dict[str, dict[str, ItemResult]] = {i.id: {} for i in usable}
    pending = [i for i in usable if not live_answer(i)]
    for tier in TIERS:
        for retrieve in (False, True):
            group = [i for i in pending if i.needs_retrieval == retrieve]
            if not group:
                continue
            for r in await make_runner([pick(tier, retrieve)]).run(group):
                out[r.item_id][tier] = r
        pending = [i for i in pending if outcome(out[i.id][tier]) == "wrong"]
        if not pending:
            break
    return out


# --- dataset rows + report -----------------------------------------------------

HEADS = ("difficulty", "risk", "task", "needs_tool", "needs_retrieval")
RULE_HEADS = ("needs_tool", "needs_retrieval")  # optional in the eval set


class LeakError(Exception):
    """A test-split item was about to be written to the training file."""


def _rules(item: EvalItem, config: AppConfig):
    text = item.input.text or ""
    return rules_profile(NormalizedRequest(app_id=item.app_id, text=text, length=len(text)), config)


def _count(values) -> dict[str, int]:
    return dict(sorted(Counter(str(v) for v in values).items()))


def build_dataset(
    items: list[EvalItem],
    results: dict[str, dict[str, ItemResult]],
    config: AppConfig,
    overrides: dict[str, dict[str, str]] | None = None,
    split: str = "train",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """One row per usable train item (sorted by id) + a label report.

    risk / task always come from the item. needs_tool / needs_retrieval come from
    the item too: set in its JSON ("metadata") or the eval set's default
    ("default": authors set them only where they apply). The rules layer is run
    on every row: a default it disagrees with goes to `spot_check`. Rows with
    unknown difficulty are kept: the trainer masks that head, learns the rest."""
    rows: list[dict[str, Any]] = []
    excluded: Counter[str] = Counter()
    agree = {h: {"checked": 0, "agree": 0} for h in RULE_HEADS}
    spot: list[dict[str, Any]] = []
    for item in sorted(items, key=lambda i: i.id):
        if why := excluded_reason(item, split):
            excluded[why] += 1
            continue
        got = results.get(item.id, {})
        diff = difficulty_for(got)
        source = {"difficulty": "small-model trick", "risk": "metadata", "task": "metadata"}
        if live_answer(item):
            diff = Difficulty(None, reason=f"live answer ({item.needs_tool}): no fixed gold")
            source["difficulty"] = "live answer"
        if fix := (overrides or {}).get(item.id):
            if fix["difficulty"] not in DIFFICULTY.values():
                raise ValueError(f"hand check {item.id}: bad difficulty {fix['difficulty']!r}")
            diff = Difficulty(fix["difficulty"], reason=f"hand check: {fix['why']}")
            source["difficulty"] = "hand check"
        rules = _rules(item, config)
        labels: dict[str, Any] = {"difficulty": diff.label, "risk": item.risk, "task": item.task}
        for head in RULE_HEADS:
            labels[head] = getattr(item, head)
            source[head] = "metadata" if head in item.model_fields_set else "default"
            ruled = getattr(rules, head)
            agree[head]["checked"] += 1
            agree[head]["agree"] += int(ruled == labels[head])
            if source[head] == "default" and ruled != labels[head]:
                spot.append({"id": item.id, "head": head, "label": labels[head], "rules": ruled})
        rows.append(
            {
                "id": item.id,
                "app_id": item.app_id,
                "source": item.source,
                "text": item.input.text,
                "labels": labels,
                "label_source": source,
                "unsolved": diff.unsolved,
                "difficulty_reason": diff.reason,
                "tiers": {t: outcome(got[t]) for t in TIERS if t in got},
                # which model answered per tier (a fallback can serve a tier; the
                # label stays per tier, as the router routes on tiers)
                "answered_by": {t: got[t].details.get("model") for t in TIERS if t in got},
            }
        )

    report = {
        "items_seen": len(items),
        "hand_checked": sum(r["label_source"]["difficulty"] == "hand check" for r in rows),
        "excluded": dict(sorted(excluded.items())),
        "rows": len(rows),
        "unsolved": sum(r["unsolved"] for r in rows),
        "difficulty_unknown": _count(
            r["difficulty_reason"] for r in rows if r["labels"]["difficulty"] is None
        ),
        "distribution": {
            h: _count(r["labels"][h] for r in rows if r["labels"][h] is not None) for h in HEADS
        },
        "label_source": {h: _count(r["label_source"][h] for r in rows) for h in HEADS},
        # how often the rules layer alone gets these heads right (the classifier's bar)
        "rules_agree": agree,
        # outcome per tier. Every row should reach small ("missing" if it didn't);
        # higher tiers count only rows that went up to them.
        "tier_outcomes": {
            t: _count(r["tiers"].get(t, "missing") for r in rows if t == "small" or t in r["tiers"])
            for t in TIERS
        },
        "fallback_answers": _count(
            t
            for r in rows
            for t, m in r["answered_by"].items()
            if m is not None and m != config.tiers[t]
        ),
        # answered (no error) but the result doesn't say by which model
        "model_unknown": _count(
            t
            for r in rows
            for t, m in r["answered_by"].items()
            if m is None and r["tiers"][t] != "error"
        ),
        # default labels the rules disagree with: check these by hand, and set the
        # field in the eval set where the rules are right
        "spot_check": spot,
    }
    return rows, report


def write_dataset(
    rows: list[dict[str, Any]],
    report: dict[str, Any],
    out_dir: Path,
    name: str = "labels_v1",
    split: str = "train",
) -> tuple[Path, Path]:
    """<name>.jsonl (one row per line, sorted by id) + <name>.report.json.
    Same input -> same bytes (no timestamps, sorted keys).
    split="test" (difficulty for scoring only) may never land in training/data."""
    if leaked := [r["id"] for r in rows if split_for(r["id"]) != split]:
        raise LeakError(f"items from another split in the {split} file: {', '.join(leaked[:5])}")
    if split != "train" and Path(out_dir).resolve() == OUT_DIR.resolve():
        raise LeakError(f"{split} labels may not be written to {OUT_DIR}")
    out_dir.mkdir(parents=True, exist_ok=True)
    data, rep = out_dir / f"{name}.jsonl", out_dir / f"{name}.report.json"
    ordered = sorted(rows, key=lambda r: r["id"])
    lines = "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in ordered)
    data.write_text(lines, encoding="utf-8", newline="\n")
    text = json.dumps(report, sort_keys=True, indent=1, ensure_ascii=False) + "\n"
    rep.write_text(text, encoding="utf-8", newline="\n")
    return data, rep


# --- real systems ----------------------------------------------------------------


class RetrieveFirstSystem(FixedSystem):
    """A fixed tier that searches the app's knowledge base first (KB items)."""

    def plan(self, has_doc: bool, has_image: bool) -> Plan:
        base = super().plan(has_doc, has_image)
        retrieve = PlanNode(id="retrieve", type="retrieve", reason="label run: KB item")
        nodes = [
            n.model_copy(update={"deps": [*n.deps, "retrieve"]}) if n.type == "generate" else n
            for n in base.nodes
        ]
        return base.model_copy(update={"nodes": [retrieve, *nodes]})


# Plain tiers reuse the Fixed A/B names, so their disk cache is shared.
PLAIN_NAMES = {tier: name for name, tier in FIXED_TIERS.items()} | {"medium": "fixed_medium"}


def make_pick(pipeline: Pipeline, config: AppConfig) -> PickSystem:
    plain = {t: FixedSystem(PLAIN_NAMES[t], t, pipeline, config) for t in TIERS}
    rag = {t: RetrieveFirstSystem(f"label_{t}_rag", t, pipeline, config) for t in TIERS}
    return lambda tier, retrieve: (rag if retrieve else plain)[tier]


# --- stand-in model for one tier (D77) -------------------------------------------


def parse_tier_model(spec: str) -> tuple[str, str]:
    """'medium=qwen/qwen3.8-27b' -> ('medium', 'qwen/qwen3.8-27b')."""
    tier, sep, model_id = spec.partition("=")
    if not sep or tier not in TIERS or not model_id:
        raise ValueError(f"--tier-model wants <{'|'.join(TIERS)}>=<model id>, got '{spec}'")
    return tier, model_id


def with_tier_model(config: AppConfig, tier: str, model_id: str) -> AppConfig:
    """Labels only: answer `tier` with another model (when the tier's own model is
    out of quota). That tier's fallback chain is emptied, so a failure stays an
    error (difficulty unknown) and never turns into another model's label."""
    data = config.model_dump()
    if model_id not in {m["id"] for m in data["models"]}:
        raise ValueError(f"unknown model '{model_id}'")
    for m in data["models"]:
        if m["id"] == model_id:
            m["fallback_only"] = False  # allowed as a tier in this label run only
    data["tiers"][tier] = model_id
    data["fallbacks"][tier] = []
    return AppConfig.model_validate(data)


# --- CLI -----------------------------------------------------------------------

OUT_DIR = REPO_ROOT / "training" / "data"
EVAL_DATA_DIR = REPO_ROOT / "eval" / "data"  # test-split difficulty (scoring only)


async def amain(argv: list[str] | None = None) -> int:
    from neuroroute.config import Secrets, load_config
    from neuroroute.providers.registry import build_registry, fake_registry

    ap = argparse.ArgumentParser(prog="neuroroute.labels")
    ap.add_argument("--dry-run", action="store_true", help="fake models, no DB, no quota")
    ap.add_argument("--no-db", action="store_true", help="dry runs only (KB items need RAG)")
    ap.add_argument("--limit", type=int, default=None, help="first N usable train items")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--cache", type=Path, default=None)
    ap.add_argument("--name", default="labels_v1")
    ap.add_argument("--set", type=Path, default=None, help="items file (default: eval set)")
    ap.add_argument("--batch", type=int, default=5)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--no-judge", action="store_true", help="open items stay unknown")
    ap.add_argument("--split", choices=("train", "test"), default="train",
                    help="test: difficulty for scoring only, written to eval/data")  # fmt: skip
    ap.add_argument("--tier-model", default=None, help="labels only, e.g. medium=<model id> (D77)")
    a = ap.parse_args(argv)

    config = load_config()
    if a.tier_model:
        config = with_tier_model(config, *parse_tier_model(a.tier_model))
    config = config.model_copy(update={"cache": config.cache.model_copy(update={"enabled": False})})
    items = load_eval_set(a.set) if a.set else load_eval_set()
    usable = [i for i in items if excluded_reason(i, a.split) is None][: a.limit]
    db = None
    if a.dry_run:
        registry = fake_registry(config)
        cache_dir, out_dir = CACHE_DIR / "dry-run", OUT_DIR / "dry-run"
    else:
        secrets = Secrets()
        if a.no_db or not secrets.database_url:
            print("a real labelling run needs the database (KB items retrieve first)",
                  file=sys.stderr)  # fmt: skip
            return 2
        registry = build_registry(config, secrets)
        db = Database(secrets.database_url.get_secret_value())
        await db.open()
        kb_apps = {i.app_id for i in usable if i.needs_retrieval}
        counts = await _chunk_counts(db)
        if missing := sorted(app for app in kb_apps if not counts.get(app)):
            print(f"knowledge base not loaded for: {', '.join(missing)}; run "
                  "`uv run python -m neuroroute.rag.ingest --all`", file=sys.stderr)  # fmt: skip
            await db.close()
            return 2
        cache_dir, out_dir = CACHE_DIR, (OUT_DIR if a.split == "train" else EVAL_DATA_DIR)
    cache_dir, out_dir = a.cache or cache_dir, a.out or out_dir
    judge = None

    def progress(r: ItemResult) -> None:
        mark = {True: "ok", False: "x", None: "-"}[r.correct]
        print(f"{r.system:<16} {r.item_id:<14} {mark:<2} {'cached' if r.cached else ''}"
              f"{(' ' + r.error[:80]) if r.error else ''}")  # fmt: skip

    def make_runner(systems: list[System]) -> Runner:
        return Runner(systems, DiskCache(cache_dir), batch_size=a.batch,
                      concurrency=a.concurrency, judge=judge, progress=progress)  # fmt: skip

    try:
        pipeline = Pipeline(config, registry, db)
        if not a.no_judge:
            from neuroroute.evaljudge import RubricJudge

            judge = RubricJudge(config, registry, DiskCache(cache_dir))
        results = await label_run(usable, make_pick(pipeline, config), make_runner, a.split)
    finally:
        if db is not None:
            await db.close()
    # the report counts every item seen (excluded ones by reason), rows = usable[:limit]
    seen = (
        items if a.limit is None else [*usable, *(i for i in items if excluded_reason(i, a.split))]
    )
    # hand-check fixes (grading errors found by reading the answers), if any
    fixes_file = out_dir / "label_overrides.json"
    fixes = json.loads(fixes_file.read_text(encoding="utf-8")) if fixes_file.is_file() else None
    rows, report = build_dataset(seen, results, config, fixes, a.split)
    report = {**report, "tiers": dict(config.tiers), "dry_run": a.dry_run}
    data, rep = write_dataset(rows, report, out_dir, a.name, a.split)
    for head, dist in report["distribution"].items():
        print(f"{head:<16} {dist}")
    print(f"unsolved {report['unsolved']}, difficulty unknown {report['difficulty_unknown']}")
    print(f"excluded {report['excluded']}")
    print(f"fallback answers {report['fallback_answers']}, model unknown {report['model_unknown']}")
    print(f"wrote {data} and {rep}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(amain()))
