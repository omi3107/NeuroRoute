"""Eval metrics (T-06.03): accuracy, cost, p50/p95 latency, escalation rate,
per-task breakdown and savings vs a baseline.

Pure functions over result rows (anything with item_id, system, correct,
cost_usd_est, ms, escalations, error), so they are easy to check by hand.
Accuracy counts only scored rows (correct is True/False); unscored open items
(judge off or judge failed) are left out and counted in `unscored`.
"""

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any, Protocol


class Row(Protocol):
    item_id: str
    system: str
    correct: bool | None
    cost_usd_est: float
    ms: float
    escalations: int
    error: str | None


def percentile(values: Iterable[float], p: float) -> float | None:
    """Linear interpolation between closest ranks (numpy's default). None if empty."""
    xs = sorted(values)
    if not xs:
        return None
    if not 0 <= p <= 100:
        raise ValueError("p must be in 0..100")
    k = (len(xs) - 1) * p / 100
    lo, hi = math.floor(k), math.ceil(k)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def group_metrics(rows: list[Row]) -> dict[str, Any]:
    n = len(rows)
    scored = [r for r in rows if r.correct is not None]
    correct = sum(1 for r in scored if r.correct)
    cost = sum(r.cost_usd_est for r in rows)
    ms = [r.ms for r in rows if r.error is None]
    return {
        "items": n,
        "scored": len(scored),
        "unscored": n - len(scored),
        "correct": correct,
        "accuracy": round(correct / len(scored), 4) if scored else None,
        "cost_usd_est": round(cost, 8),
        "cost_per_item": round(cost / n, 8) if n else None,
        "p50_ms": _r(percentile(ms, 50)),
        "p95_ms": _r(percentile(ms, 95)),
        "escalation_rate": round(sum(1 for r in rows if r.escalations > 0) / n, 4) if n else None,
        "errors": sum(1 for r in rows if r.error is not None),
    }


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def by_system(rows: Iterable[Row]) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        groups[r.system].append(r)
    return {s: group_metrics(g) for s, g in groups.items()}


def by_task(rows: Iterable[Row], task_of: Mapping[str, str]) -> dict[str, dict[str, dict]]:
    """{task: {system: metrics}}. `task_of` maps item id -> task (from the eval set)."""
    groups: dict[str, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        groups[task_of.get(r.item_id, "unknown")][r.system].append(r)
    return {t: {s: group_metrics(g) for s, g in sg.items()} for t, sg in sorted(groups.items())}


def savings(metrics: Mapping[str, Mapping[str, Any]], system: str, baseline: str) -> dict | None:
    """Cost saved and accuracy change of `system` vs `baseline` (same items).
    saving_pct = (baseline cost - system cost) / baseline cost x 100."""
    a, b = metrics.get(system), metrics.get(baseline)
    if not a or not b:
        return None
    base_cost = b["cost_usd_est"]
    acc = None
    if a["accuracy"] is not None and b["accuracy"] is not None:
        acc = round(a["accuracy"] - b["accuracy"], 4)
    return {
        "vs": baseline,
        "saving_pct": round((base_cost - a["cost_usd_est"]) / base_cost * 100, 2)
        if base_cost > 0
        else None,
        "accuracy_delta": acc,
    }


def report(
    rows: list[Row], task_of: Mapping[str, str], system: str = "neuroroute"
) -> dict[str, Any]:
    """Everything charts (06.04) and the README need, in one dict."""
    systems = by_system(rows)
    tasks = by_task(rows, task_of)
    baselines = [s for s in systems if s != system]
    return {
        "systems": systems,
        "savings": {b: savings(systems, system, b) for b in baselines},
        "by_task": tasks,
        "task_savings": {
            t: {b: savings(m, system, b) for b in baselines if b in m} for t, m in tasks.items()
        },
    }
