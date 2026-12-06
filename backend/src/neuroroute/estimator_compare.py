"""Rules-only vs rules + classifier estimator, on the eval set's test split (T-07.03).

No model calls and no quota: the judge is NOT called, only counted (a request
whose confidence is below `estimator.unsure_below` would call it). Reports per
side: judge-call rate, accuracy of the heads the eval set labels (task, risk,
needs_tool, needs_retrieval), tier mix after the safer path, an estimated
routing cost (shadow price of each tier's model at a fixed 500 in / 300 out
tokens), and estimator latency on this CPU (p50 / p95).

The classifier never saw test items (it trains on the train split only).
Difficulty: scored on test items that have a label in eval/data/test_difficulty_v1.jsonl
(the small-model trick run on the test split for scoring only: `neuroroute.labels
--split test`); never used for training.

From backend/: uv run python -m neuroroute.estimator_compare
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from neuroroute.config import AppConfig
from neuroroute.cost import shadow_cost
from neuroroute.evalset import REPO_ROOT, EvalItem, load_eval_set
from neuroroute.pipeline.estimator import rules_profile, safer_path
from neuroroute.pipeline.normalizer import Normalizer
from neuroroute.pipeline.types import InferRequest, TaskProfile

HEADS = ("task", "risk", "needs_tool", "needs_retrieval")
TIER = {"easy": "small", "medium": "medium", "hard": "large"}
TOKENS_IN, TOKENS_OUT = 500, 300
DEFAULT_OUT = REPO_ROOT / "eval" / "results" / "estimator_compare.json"
DIFFICULTY_FILE = REPO_ROOT / "eval" / "data" / "test_difficulty_v1.jsonl"


def load_difficulty(path: Path = DIFFICULTY_FILE) -> dict[str, str]:
    """id -> difficulty for test items with a known label (unknown rows skipped)."""
    if not path.is_file():
        return {}
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return {r["id"]: r["labels"]["difficulty"] for r in rows if r["labels"].get("difficulty")}


def _difficulty_score(pairs: list[tuple[str, str]]) -> dict:
    """Accuracy + macro-F1 over the classes seen in gold or predictions."""
    if not pairs:
        return {"n": 0}
    f1s = []
    for c in sorted({x for pair in pairs for x in pair}):
        tp = sum(g == c and p == c for g, p in pairs)
        fp = sum(g != c and p == c for g, p in pairs)
        fn = sum(g == c and p != c for g, p in pairs)
        f1s.append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    return {
        "n": len(pairs),
        "accuracy": round(sum(g == p for g, p in pairs) / len(pairs), 3),
        "macro_f1": round(sum(f1s) / len(f1s), 3),
    }


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[min(int(q * len(xs)), len(xs) - 1)], 2) if xs else 0.0


def _side(items: list[EvalItem], profiles: list[TaskProfile], ms: list[float], config, gold):
    cut = config.estimator.unsure_below
    judged = sum(p.estimator_confidence < cut for p in profiles)
    final = [safer_path(p, config) for p in profiles]
    mix = {t: 0 for t in TIER.values()}
    cost = 0.0
    for p in final:
        tier = TIER[p.difficulty]
        mix[tier] += 1
        cost += shadow_cost(config, config.tiers[tier], TOKENS_IN, TOKENS_OUT).usd
    n = len(items)
    return {
        "judge_call_rate": round(judged / n, 3),
        "accuracy": {
            h: round(
                sum(getattr(p, h) == getattr(i, h) for p, i in zip(profiles, items, strict=True))
                / n,
                3,
            )
            for h in HEADS
        },
        "difficulty": _difficulty_score(
            [
                (gold[i.id], p.difficulty)
                for p, i in zip(profiles, items, strict=True)
                if i.id in gold
            ]
        ),
        "tier_mix": mix,
        "est_cost_usd": round(cost / n, 6),
        "ms_p50": _pct(ms, 0.5),
        "ms_p95": _pct(ms, 0.95),
    }


async def compare(
    items: list[EvalItem], config: AppConfig, layer, difficulty: dict[str, str] | None = None
) -> dict:
    gold = difficulty or {}
    norm = Normalizer(config)
    reqs = [norm.normalize(InferRequest(app_id=i.app_id, text=i.input.text)) for i in items]
    if reqs:  # warm-up: first ONNX run loads kernels
        await layer.refine(reqs[0], rules_profile(reqs[0], config))
    rules, rules_ms, both, both_ms = [], [], [], []
    for r in reqs:
        t0 = time.perf_counter()
        p = rules_profile(r, config)
        t1 = time.perf_counter()
        q, _ = await layer.refine(r, p)
        t2 = time.perf_counter()
        rules.append(p)
        rules_ms.append((t1 - t0) * 1000)
        both.append(q)
        both_ms.append((t2 - t0) * 1000)
    return {
        "items": len(items),
        "split": "test",
        "unsure_below": config.estimator.unsure_below,
        "rules_only": _side(items, rules, rules_ms, config, gold),
        "with_classifier": _side(items, both, both_ms, config, gold),
        "note": (
            "judge not called (rate only); cost = shadow price of the tier model at "
            f"{TOKENS_IN} in / {TOKENS_OUT} out tokens per request"
        ),
    }


async def amain(argv=None) -> int:
    from neuroroute.config import load_config
    from neuroroute.pipeline.classifier import build_layer

    ap = argparse.ArgumentParser(prog="neuroroute.estimator_compare")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args(argv)
    config = load_config()
    layer = build_layer(config)
    if layer is None:
        print("classifier model not found; export it first (training: nr_train.export)",
              file=sys.stderr)  # fmt: skip
        return 2
    items = [
        i for i in load_eval_set()
        if i.split == "test" and (i.input.text or "").strip() and not i.input.file_refs()
    ]  # fmt: skip
    rep = await compare(items, config, layer, load_difficulty())
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    for side in ("rules_only", "with_classifier"):
        s = rep[side]
        print(f"{side:<16} judge {s['judge_call_rate']:.0%}  acc {s['accuracy']}  "
              f"difficulty {s['difficulty']}  "
              f"mix {s['tier_mix']}  cost ${s['est_cost_usd']:.6f}  "
              f"p50 {s['ms_p50']} ms  p95 {s['ms_p95']} ms")  # fmt: skip
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(amain()))
