"""Threshold tuning on the TRAIN split (T-06.07, D14). No model calls, no quota.

Picks the confidence pass mark per risk level from saved train-split eval runs:
for each candidate threshold it replays every scored item offline ("would this
answer have been escalated, and what would that cost and score?") and keeps the
threshold whose accuracy is >= the quality bar - `tolerance`: on low risk the
cheapest, on high risk the safest (highest) of those (D79). Quality bar = the
best grid accuracy; Fixed A's accuracy on the same items is reported next to it
(`--bar fixed_a` uses it as the bar instead, the ticket's original rule: on
train2 that trades ~1 point of accuracy for ~3% cost, so it is not the default).
Default tolerance 0: on ~160 items one point is ~2 answers, so no measured accuracy is traded away.

Replay rules (all from saved data, nothing re-run):
- Item NOT escalated in the run: its first-plan score is the final score `s`.
  Under threshold t it escalates iff s < t.
- Item escalated in the run: the first-plan score is in `details.first_score`
  (runs after T-06.07 log it); older runs only tell us it was below the old
  pass mark, so for t below that mark we keep it escalated (cost counted, a
  conservative choice) and say so in the report.
- Escalated outcome: the run's own result if it escalated; else the labelling
  ladder's next-tier verdict (training/data/labels_*.jsonl); else Fixed A's
  result for the item (large model); else "right" when the small answer was
  right (a stronger model rarely breaks a right answer), else "wrong".
- Cost: the item's own cost; an escalation adds one medium-tier call priced at
  the item's own token counts (config prices, shadow cost D19). Observed costs
  can't be used for this: on train1 the slow small model spent more thinking
  tokens than the medium escalation, which would make every escalation "free".

Split guard: refuses any run whose split isn't "train" or that holds an item the
eval set marks as test. Test items are never read.

From backend/: uv run python -m neuroroute.tuning ../eval/results/train2.json [more] [--write]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from neuroroute.config import load_config
from neuroroute.cost import shadow_cost
from neuroroute.evalset import REPO_ROOT, load_eval_set

CONFIG = REPO_ROOT / "backend" / "config" / "neuroroute.yaml"
LABEL_FILES = sorted((REPO_ROOT / "training" / "data").glob("labels_*.jsonl"))
DEFAULT_OUT = REPO_ROOT / "eval" / "results" / "tuning_v1.json"
GRID = [round(0.50 + 0.05 * i, 2) for i in range(11)]  # 0.50 .. 1.00
MIN_ITEMS = 20  # fewer scored items for a risk level -> keep the hand-set value


class SplitLeak(ValueError):
    """The run is not a pure train-split run."""


@dataclass(frozen=True)
class Item:
    id: str
    risk: str
    score: float | None  # first-plan score; None = unknown (old run, escalated)
    escalated: bool
    small_right: bool | None
    esc_right: bool
    cost: float  # cost of what actually ran
    esc_cost: float = 0.0  # what one escalation adds for this item


def check_split(run: dict[str, Any], test_ids: set[str]) -> None:
    if run.get("split") != "train":
        raise SplitLeak(f"run split is {run.get('split')!r}, tuning needs 'train'")
    leaked = sorted({r["item_id"] for r in run.get("results", [])} & test_ids)
    if leaked:
        raise SplitLeak(f"{len(leaked)} test item(s) in the run, e.g. {leaked[:3]}")


def load_ladder(files: list[Path] = LABEL_FILES) -> dict[str, dict[str, str]]:
    """item id -> {tier: "right"|"wrong"} from the labelling runs (train only)."""
    out: dict[str, dict[str, str]] = {}
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                out.setdefault(row["id"], {}).update(row.get("tiers") or {})
    return out


def fixed_a_results(run: dict[str, Any]) -> dict[str, bool]:
    """item id -> Fixed A right/wrong (scored rows only)."""
    return {
        r["item_id"]: bool(r["correct"])
        for r in run.get("results", [])
        if r.get("system") == "fixed_a" and r.get("correct") is not None
    }


def build_items(
    run: dict[str, Any], ladder: dict[str, dict[str, str]], price: Any = None
) -> list[Item]:
    """`price(tokens_in, tokens_out) -> usd` of one escalation; None = free (tests)."""
    items = []
    big = fixed_a_results(run)
    for r in run["results"]:
        if r.get("system") != "neuroroute" or r.get("correct") is None:
            continue  # unscored items can't count either way
        det = r.get("details") or {}
        esc = (r.get("escalations") or 0) > 0
        tiers = ladder.get(r["item_id"], {})
        if esc:
            small = {"right": True, "wrong": False}.get(tiers.get("small", ""))
            score = det.get("first_score")
            esc_right = bool(r["correct"])
        else:
            small = bool(r["correct"])
            score = r.get("confidence")
            nxt = tiers.get("medium") or tiers.get("large")
            if nxt:
                esc_right = nxt == "right"
            elif r["item_id"] in big:
                esc_right = big[r["item_id"]]
            else:
                esc_right = bool(small)
        items.append(
            Item(
                id=r["item_id"],
                risk=det.get("risk") or "low",
                score=score,
                escalated=esc,
                small_right=small,
                esc_right=esc_right,
                cost=float(r.get("cost_usd_est") or 0.0),
                esc_cost=price(int(r.get("tokens_in") or 0), int(r.get("tokens_out") or 0))
                if price
                else 0.0,
            )
        )
    return items


def replay(items: list[Item], t: float) -> dict[str, float]:
    right = 0
    cost = 0.0
    escalations = 0
    for i in items:
        if i.escalated:
            # Known score: re-decide. Unknown: it was below `old`; keep it escalated.
            goes = i.score < t if i.score is not None else True
            if goes:
                right += i.esc_right
                cost += i.cost
                escalations += 1
            else:
                right += bool(i.small_right)
                cost += max(0.0, i.cost - i.esc_cost)
        else:
            if i.score is not None and i.score < t:
                right += i.esc_right
                cost += i.cost + i.esc_cost
                escalations += 1
            else:
                right += bool(i.small_right)
                cost += i.cost
    n = max(1, len(items))
    return {
        "threshold": t,
        "accuracy": round(right / n, 4),
        "cost_per_item": round(cost / n, 8),
        "escalation_rate": round(escalations / n, 4),
    }


def pick(
    rows: list[dict[str, float]],
    tolerance: float,
    bar: float | None = None,
    prefer: str = "cost",
) -> dict[str, float]:
    """Rows with accuracy >= bar - tolerance (bar default: best row's); no row
    reaches it -> the most accurate rows. Among them: prefer="cost" -> cheapest;
    prefer="safety" -> highest threshold (high risk: on a tie, escalate more)."""
    best = max(r["accuracy"] for r in rows)
    floor = (best if bar is None else bar) - tolerance
    ok = [r for r in rows if r["accuracy"] >= floor - 1e-9]
    if not ok:
        ok = [r for r in rows if r["accuracy"] >= best - 1e-9]
    if prefer == "safety":
        return max(ok, key=lambda r: (r["threshold"], r["accuracy"]))
    return min(ok, key=lambda r: (r["cost_per_item"], -r["accuracy"]))


def tune(
    run: dict[str, Any],
    test_ids: set[str],
    current: dict[str, float],
    ladder: dict[str, dict[str, str]],
    tolerance: float = 0.0,
    price: Any = None,
    bar_mode: str = "best",
) -> dict[str, Any]:
    """bar_mode "best": keep the best measured accuracy (default, D79);
    "fixed_a": only match Fixed A (the ticket's original bar; cheaper, less accurate)."""
    check_split(run, test_ids)
    items = build_items(run, ladder, price)
    big = fixed_a_results(run)
    out: dict[str, Any] = {
        "run": run.get("name"),
        "split": "train",
        "tolerance": tolerance,
        "risk": {},
    }
    for risk, old in current.items():
        mine = [i for i in items if i.risk == risk]
        unknown = sum(1 for i in mine if i.escalated and i.score is None)
        entry: dict[str, Any] = {"items": len(mine), "old": old, "unknown_first_score": unknown}
        if len(mine) < MIN_ITEMS:
            entry.update(new=old, kept_because=f"only {len(mine)} scored items (< {MIN_ITEMS})")
        else:
            rows = [replay(mine, t) for t in GRID]
            fixed_a = None
            if all(i.id in big for i in mine):  # Fixed A scored every item: comparable
                fixed_a = round(sum(big[i.id] for i in mine) / len(mine), 4)
                entry["fixed_a_accuracy"] = fixed_a
            use_fixed_a = bar_mode == "fixed_a" and fixed_a is not None
            prefer = "safety" if risk == "high" else "cost"
            best = pick(rows, tolerance, fixed_a if use_fixed_a else None, prefer)
            entry.update(
                quality_bar="fixed_a" if use_fixed_a else "best_grid",
                tie_break=prefer,
                grid=rows,
                before=replay(mine, old),
                after=best,
                new=best["threshold"],
            )
        out["risk"][risk] = entry
    return out


def merge_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """One train run from several (e.g. eval set + extra high-risk items). A later
    run's row for the same (system, item) replaces an earlier one."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for r in runs:
        for row in r.get("results", []):
            rows[(row.get("system"), row["item_id"])] = row
    splits = {r.get("split") for r in runs}
    return {
        "name": "+".join(str(r.get("name")) for r in runs),
        "split": splits.pop() if len(splits) == 1 else "mixed",
        "results": list(rows.values()),
    }


_BLOCK = re.compile(r"(^thresholds:\s*\n(?:[ \t]+.*\n)+)", re.M)


def write_config(text: str, new: dict[str, float], note: str) -> str:
    """Replace `thresholds:` values in the YAML text, keeping its comments and layout."""
    m = _BLOCK.search(text)
    if not m:
        raise ValueError("no thresholds: block in config")
    block = m.group(1)
    for risk, v in new.items():
        block, n = re.subn(
            rf"(^[ \t]+{risk}:[ \t]*)[0-9.]+[^\n]*",
            rf"\g<1>{v:.2f}  # {note}",
            block,
            count=1,
            flags=re.M,
        )
        if n != 1:
            raise ValueError(f"no thresholds.{risk} in config")
    return text[: m.start()] + block + text[m.end() :]


def current_thresholds(text: str) -> dict[str, float]:
    m = _BLOCK.search(text)
    if not m:
        raise ValueError("no thresholds: block in config")
    return {k: float(v) for k, v in re.findall(r"^[ \t]+(\w+):[ \t]*([0-9.]+)", m.group(1), re.M)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="neuroroute.tuning", description=__doc__.split("\n")[0])
    p.add_argument("runs", type=Path, nargs="+", help="train-split eval run JSON file(s)")
    p.add_argument("--tolerance", type=float, default=0.0)
    p.add_argument(
        "--bar",
        choices=["best", "fixed_a"],
        default="best",
        help="quality bar: best measured accuracy (default) or Fixed A's",
    )
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--write", action="store_true", help="write the new thresholds into the config")
    a = p.parse_args(argv)
    test_ids = {i.id for i in load_eval_set() if i.split == "test"}
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in a.runs]
    try:
        for r in runs:
            check_split(r, test_ids)
    except SplitLeak as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    run = merge_runs(runs)
    text = CONFIG.read_text(encoding="utf-8")
    try:
        config = load_config()
        medium = config.tiers["medium"]
        report = tune(
            run,
            test_ids,
            current_thresholds(text),
            load_ladder(),
            a.tolerance,
            price=lambda tin, tout: shadow_cost(config, medium, tin, tout).usd,
            bar_mode=a.bar,
        )
        report["escalation_priced_as"] = medium
    except SplitLeak as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    a.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for risk, e in report["risk"].items():
        if "after" in e:
            b, f = e["before"], e["after"]
            print(
                f"{risk}: {e['old']} -> {e['new']}"
                f"  acc {b['accuracy']} -> {f['accuracy']}"
                f", $/item {b['cost_per_item']} -> {f['cost_per_item']}"
                f", esc {b['escalation_rate']} -> {f['escalation_rate']}"
                f" ({e['unknown_first_score']} items with unknown first score)"
            )
        else:
            print(f"{risk}: kept {e['old']} ({e['kept_because']})")
    if a.write:
        new = {r: e["new"] for r, e in report["risk"].items()}
        CONFIG.write_text(
            write_config(text, new, f"tuned on train ({report['run']}), T-06.07"), encoding="utf-8"
        )
        print(f"wrote {CONFIG}")
    print(f"report: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
