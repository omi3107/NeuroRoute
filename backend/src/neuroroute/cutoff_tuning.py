"""Complexity cut-off tuning on the TRAIN split (T-06.07 v3). No model calls.

The planner sends a request to the small / medium / large tier by its
complexity score (`complexity_cutoffs` in the config). This picks the two
cut-offs from data instead of by hand.

Data (all train-only):
- Out-of-fold classifier scores (`training/results/oof_v4.json`, from
  `nr_train.cv --oof-out`): each row's score comes from a model that never saw
  that row, so the scores are as honest as on new requests.
- The labelling ladder (`training/data/labels_*.jsonl`): which tier first got
  the item right (small -> medium -> large, stops at the first right one).
  A tier at or above that one counts as right; below it, wrong. Unsolved = wrong
  everywhere. (Assumption: a stronger tier doesn't break a right answer.)
- From train eval runs: `p_catch`, the share of wrong first answers whose
  confidence was under the pass mark (so they escalate one tier).

Replay for cut-offs (m, l): tier = large if score >= l, medium if >= m, else
small. A wrong answer escalates one tier at a time (each step caught with
p_catch) up to large; expected accuracy and cost count every step. Cost = one
call per tier tried at a fixed typical token count: only the comparison between
cut-offs matters.

Pick: highest expected accuracy among cut-offs costing at most `max_cost_rise`
(default 2%) more than the current ones, then cheapest. Without a cost cap the
most accurate pick is always "send more to bigger tiers", which is a product
choice, not tuning; the report (`eval/results/cutoffs_v1.json`) keeps the full
accuracy-vs-cost frontier for that choice. The current cut-offs are kept unless
the pick is strictly better.

Approximations: one p_catch for every tier and risk; verify/check calls not
priced; the live score also mixes in the rules layer and the "unsure -> one
tier up" step, while this replays the classifier part (said in the report).

From backend/:
  uv run python -m neuroroute.cutoff_tuning ../training/results/oof_v4.json \
      ../eval/results/train2.json ../eval/results/train2_high.json [--write]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from neuroroute.config import load_config
from neuroroute.cost import shadow_cost
from neuroroute.evalset import REPO_ROOT, load_eval_set
from neuroroute.tuning import (
    CONFIG,
    SplitLeak,
    build_items,
    check_split,
    current_thresholds,
    load_ladder,
    merge_runs,
)

TIERS = ("small", "medium", "large")
GRID_MEDIUM = [round(0.15 + 0.05 * i, 2) for i in range(10)]  # 0.15 .. 0.60
GRID_LARGE = [round(0.40 + 0.05 * i, 2) for i in range(11)]  # 0.40 .. 0.90
TYPICAL_TOKENS = (400, 300)  # in, out: only the ratio between tiers matters
DEFAULT_OUT = REPO_ROOT / "eval" / "results" / "cutoffs_v1.json"


def first_right(tiers: dict[str, str]) -> int | None:
    """Rank of the first tier that got the item right; None = unsolved."""
    for rank, t in enumerate(TIERS):
        if tiers.get(t) == "right":
            return rank
    return None


def p_catch(run: dict[str, Any], thresholds: dict[str, float], ladder: dict) -> dict[str, Any]:
    """Share of wrong first answers that would escalate (score < pass mark)."""
    wrong = [i for i in build_items(run, ladder) if i.small_right is False and i.score is not None]
    caught = [i for i in wrong if i.score < thresholds.get(i.risk, thresholds["low"])]
    return {"n_wrong": len(wrong), "caught": len(caught), "p": len(caught) / max(len(wrong), 1)}


def tier_for(score: float, medium: float, large: float) -> int:
    """Tier rank the planner picks for a score (same rule as Planner._tier)."""
    return 2 if score >= large else 1 if score >= medium else 0


def replay(
    rows: list[tuple[float, int | None]],
    medium: float,
    large: float,
    p: float,
    price: list[float],
) -> dict[str, Any]:
    """rows: (score, rank of the first right tier or None). `price` by tier rank.
    A wrong answer escalates one tier at a time, each step caught with p."""
    right, cost, mix = 0.0, 0.0, [0, 0, 0]
    for score, needed in rows:
        tier = tier_for(score, medium, large)
        mix[tier] += 1
        reach = 1.0  # chance the request gets to this tier at all
        for t in range(tier, len(TIERS)):
            cost += reach * price[t]
            if needed is not None and t >= needed:
                right += reach
                break
            reach *= p  # wrong here: goes up only if the check catches it
    n = max(len(rows), 1)
    return {
        "medium": medium,
        "large": large,
        "accuracy": round(right / n, 4),
        "cost_per_item": round(cost / n, 8),
        "tier_mix": dict(zip(TIERS, mix, strict=True)),
    }


def tune_cutoffs(
    oof: dict[str, Any],
    ladder: dict[str, dict[str, str]],
    test_ids: set[str],
    current: dict[str, float],
    p: float,
    price: list[float],
    max_cost_rise: float = 0.02,
) -> dict[str, Any]:
    scores = oof.get("scores") or {}
    leaked = sorted(set(scores) & test_ids)
    if leaked:
        raise SplitLeak(f"{len(leaked)} test item(s) in the scores, e.g. {leaked[:3]}")
    rows = [(s["score"], first_right(ladder[i])) for i, s in scores.items() if ladder.get(i)]
    if not rows:
        raise ValueError("no out-of-fold score with a ladder verdict to tune on")
    grid = [replay(rows, m, lg, p, price) for m in GRID_MEDIUM for lg in GRID_LARGE if lg > m]
    before = replay(rows, current["medium"], current["large"], p, price)
    cap = before["cost_per_item"] * (1 + max_cost_rise)
    allowed = [r for r in grid if r["cost_per_item"] <= cap] or [before]
    best = min(allowed, key=lambda r: (-r["accuracy"], r["cost_per_item"], -r["medium"]))
    better = (best["accuracy"], -best["cost_per_item"]) > (
        before["accuracy"],
        -before["cost_per_item"],
    )
    pick = best if better else before
    return {
        "items": len(rows),
        "no_ladder_verdict": len(scores) - len(rows),
        "unsolved": sum(1 for _, need in rows if need is None),
        "p_catch": p,
        "tier_price_usd": dict(zip(TIERS, price, strict=True)),
        "old": current,
        "new": {"medium": pick["medium"], "large": pick["large"]},
        "before": before,
        "after": pick,
        "max_cost_rise": max_cost_rise,
        "frontier": frontier(grid),
        "grid": grid,
        "note": "classifier score only; live score also mixes rules + unsure-step-up",
    }


def frontier(grid: list[dict]) -> list[dict]:
    """Cut-offs where no cheaper option is as accurate (cost ascending)."""
    out, best = [], -1.0
    for r in sorted(grid, key=lambda r: (r["cost_per_item"], -r["accuracy"])):
        if r["accuracy"] > best:
            best = r["accuracy"]
            out.append({k: r[k] for k in ("medium", "large", "accuracy", "cost_per_item")})
    return out


# block = header + indented lines; the last one may lack a newline (end of file)
_BLOCK = re.compile(r"(^complexity_cutoffs:[ \t]*\r?\n(?:[ \t]+.*(?:\n|$))+)", re.M)


def _block(text: str) -> re.Match[str]:
    m = _BLOCK.search(text)
    if not m:
        raise ValueError("no complexity_cutoffs block in config")
    return m


def current_cutoffs(text: str) -> dict[str, float]:
    found = re.findall(r"^[ \t]+(medium|large):[ \t]*([0-9.]+)", _block(text)[1], re.M)
    out = {k: float(v) for k, v in found}
    if set(out) != {"medium", "large"}:
        raise ValueError(f"complexity_cutoffs needs medium and large, found {sorted(out)}")
    return out


def write_cutoffs(text: str, new: dict[str, float], note: str) -> str:
    m = _block(text)
    block = m[1]
    for k, v in new.items():
        block, n = re.subn(
            rf"^([ \t]+){k}:[^\r\n]*",  # keeps the line's own ending (CRLF or LF)
            lambda g, k=k, v=v: f"{g[1]}{k}: {v:.2f}   # score >= {v:.2f} -> {k}; {note}",
            block,
            count=1,
            flags=re.M,
        )
        if n != 1:
            raise ValueError(f"no '{k}' line in complexity_cutoffs")
    return text[: m.start(1)] + block + text[m.end(1) :]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="neuroroute.cutoff_tuning", description=__doc__.split("\n")[0]
    )
    ap.add_argument("oof", type=Path, help="out-of-fold scores JSON (nr_train.cv --oof-out)")
    ap.add_argument("runs", type=Path, nargs="+", help="train-split eval runs (for p_catch)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--max-cost-rise", type=float, default=0.02, help="0.02 = +2%% cost allowed")
    ap.add_argument("--write", action="store_true", help="write the new cut-offs into the config")
    a = ap.parse_args(argv)
    test_ids = {i.id for i in load_eval_set() if i.split == "test"}
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in a.runs]
    try:
        for r in runs:
            check_split(r, test_ids)
        text = CONFIG.read_text(encoding="utf-8")
        ladder = load_ladder()
        catch = p_catch(merge_runs(runs), current_thresholds(text), ladder)
        config = load_config()
        price = [shadow_cost(config, config.tiers[t], *TYPICAL_TOKENS).usd for t in TIERS]
        oof = json.loads(a.oof.read_text(encoding="utf-8"))
        report = tune_cutoffs(
            oof, ladder, test_ids, current_cutoffs(text), catch["p"], price, a.max_cost_rise
        )
    except (SplitLeak, ValueError) as e:  # test ids, empty scores, bad config block
        print(f"refused: {e}", file=sys.stderr)
        return 2
    report["p_catch_from"] = {**catch, "runs": [f.name for f in a.runs]}
    report["oof_from"] = {"file": a.oof.name, "config": oof.get("config"), "k": oof.get("k")}
    a.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    b, f = report["before"], report["after"]
    print(
        f"cut-offs {report['old']} -> {report['new']} on {report['items']} items"
        f" (p_catch {catch['p']:.2f}): acc {b['accuracy']} -> {f['accuracy']},"
        f" $/item {b['cost_per_item']} -> {f['cost_per_item']},"
        f" mix {b['tier_mix']} -> {f['tier_mix']}"
    )
    if a.write and report["new"] != report["old"]:
        CONFIG.write_text(
            write_cutoffs(text, report["new"], "tuned on train OOF, T-06.07 v3"), encoding="utf-8"
        )
        print(f"wrote {CONFIG}")
    print(f"report: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
