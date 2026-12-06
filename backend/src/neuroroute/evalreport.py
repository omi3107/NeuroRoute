"""Eval report (T-06.04): one command turns a run JSON into charts + summary.

    uv run python -m neuroroute.evalreport ../eval/results/<run>.json [--out DIR]

Writes report.json (chart data for the UI, Recharts-ready), report.md (metrics
table + savings + calibration verdict), cost_vs_accuracy.png, calibration.png.

Calibration (D29): confidence is a reliability score, *not calibrated until
validated*. We bucket neuroroute's test-split scored answers into 10 confidence
buckets and compare mean confidence with real accuracy (ECE = weighted mean gap).
Only with >= MIN_ITEMS items and ECE <= MAX_ECE do we call it calibrated.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from neuroroute.config import AppConfig, load_config
from neuroroute.evalmetrics import report as metrics_report
from neuroroute.evalrun import ItemResult
from neuroroute.evalset import split_for

BUCKETS = 10
MIN_ITEMS = 30
MAX_ECE = 0.10
NOTE = (
    "Confidence is a reliability score, not a probability: not calibrated until "
    f"validated on the test split (>= {MIN_ITEMS} items, ECE <= {MAX_ECE})."
)


def calibration(
    rows: list[ItemResult], system: str = "neuroroute", split: str | None = "test"
) -> dict[str, Any]:
    """`split=None` = every row (used for the train-split fit check)."""
    pts = [
        (r.confidence, bool(r.correct))
        for r in rows
        if r.system == system
        and r.confidence is not None
        and r.correct is not None
        and r.error is None
        and (split is None or split_for(r.item_id) == split)
    ]
    for c, _ in pts:
        if not 0.0 <= c <= 1.0:
            raise ValueError(f"confidence out of 0..1: {c}")
    groups: list[list[tuple[float, bool]]] = [[] for _ in range(BUCKETS)]
    for c, ok in pts:
        groups[min(int(c * BUCKETS), BUCKETS - 1)].append((c, ok))
    buckets, ece = [], 0.0
    for b, g in enumerate(groups):
        conf = sum(c for c, _ in g) / len(g) if g else None
        acc = sum(ok for _, ok in g) / len(g) if g else None
        if g:
            ece += len(g) / len(pts) * abs(acc - conf)
        buckets.append(
            {
                "lo": b / BUCKETS,
                "hi": (b + 1) / BUCKETS,
                "n": len(g),
                "mean_confidence": None if conf is None else round(conf, 4),
                "accuracy": None if acc is None else round(acc, 4),
            }
        )
    n = len(pts)
    ece_r = round(ece, 4) if n else None
    if n < MIN_ITEMS:
        status = "not validated"
    else:
        status = "calibrated on test split" if ece_r <= MAX_ECE else "not calibrated"
    return {"system": system, "n": n, "ece": ece_r, "status": status, "note": NOTE,
            "buckets": buckets}  # fmt: skip


def fair_costs(rows: list[ItemResult], tiers: dict[str, str], config: AppConfig) -> dict:
    """Fixed (one-tier) systems: how many items a fallback model answered, and the
    cost per item if the tier's own model had answered them all (D84: Fixed A's
    raw cost was inflated by fallbacks to a pricier model)."""
    out: dict[str, Any] = {}
    for s in sorted({r.system for r in rows}):
        mine = [r for r in rows if r.system == s]
        used = {t for r in mine for t in r.details.get("tiers", [])}
        if len(used) != 1 or (tier := used.pop()) not in tiers:
            continue  # routed system (several tiers) or unknown tier
        main = config.model(tiers[tier])
        price = (
            sum(
                r.tokens_in * main.price_in_per_1m + r.tokens_out * main.price_out_per_1m
                for r in mine
            )
            / 1e6
        )
        out[s] = {
            "tier_model": main.id,
            "fallback_items": sum(r.details.get("model") != main.id for r in mine),
            "fair_cost_per_item": round(price / len(mine), 6),
        }
    return out


def build(run: dict[str, Any], config: AppConfig | None = None) -> dict[str, Any]:
    rows = [ItemResult.model_validate(x) for x in run.get("results", [])]
    rep = run.get("report") or metrics_report(rows, {})
    systems = rep["systems"]
    order = sorted(systems, key=lambda s: (s != "neuroroute", s))
    table = [{"system": s, **systems[s]} for s in order]
    return {
        "name": run.get("name"),
        "split": run.get("split"),
        "cost_vs_accuracy": [
            {
                "system": s,
                "accuracy": systems[s]["accuracy"],
                "cost_per_item": systems[s]["cost_per_item"],
            }
            for s in order
        ],  # fmt: skip
        "table": table,
        "savings": rep.get("savings", {}),
        "by_task": rep.get("by_task", {}),
        "calibration": calibration(rows),
        "fair_cost": fair_costs(rows, run["tiers"], config) if config and run.get("tiers") else {},
    }


def _fmt(x: Any, pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.1f}%" if pct else f"{x:g}"


def markdown(data: dict[str, Any]) -> str:
    lines = [f"# Eval report: {data.get('name') or 'run'}", ""]
    lines += [
        "| System | Accuracy | Scored | Cost/item ($) | p50 ms | p95 ms | Escalation | Errors |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for t in data["table"]:
        lines.append(
            f"| {t['system']} | {_fmt(t['accuracy'], True)} | {t['scored']}/{t['items']} "
            f"| {_fmt(t['cost_per_item'])} | {_fmt(t['p50_ms'])} | {_fmt(t['p95_ms'])} "
            f"| {_fmt(t['escalation_rate'], True)} | {t['errors']} |"
        )
    lines += ["", "## Savings (neuroroute vs baseline)", ""]
    for b, s in data["savings"].items():
        if s:
            sp = "n/a" if s["saving_pct"] is None else f"{s['saving_pct']}%"
            lines.append(f"- vs {b}: cost saved {sp}, accuracy change {_fmt(s['accuracy_delta'])}")
    if data.get("fair_cost"):
        lines += ["", "## Fixed systems at their own model's price", ""]
        for name, f in data["fair_cost"].items():
            lines.append(
                f"- {name}: {f['fallback_items']} items answered by a fallback; "
                f"all at {f['tier_model']} price: {_fmt(f['fair_cost_per_item'])}/item"
            )
    c = data["calibration"]
    lines += [
        "",
        "## Calibration (neuroroute, test split)",
        "",
        f"- Status: **{c['status']}** ({c['n']} items, ECE {_fmt(c['ece'])})",
        f"- {c['note']}",
        "",
        "![cost vs accuracy](cost_vs_accuracy.png)",
        "![calibration](calibration.png)",
        "",
    ]
    return "\n".join(lines)


def _charts(data: dict[str, Any], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 4))
    for p in data["cost_vs_accuracy"]:
        if p["accuracy"] is None or p["cost_per_item"] is None:
            continue
        ax.scatter(p["cost_per_item"], p["accuracy"] * 100, s=60)
        ax.annotate(p["system"], (p["cost_per_item"], p["accuracy"] * 100),
                    textcoords="offset points", xytext=(6, 4))  # fmt: skip
    ax.set_xlabel("Estimated cost per item (USD)")
    ax.set_ylabel("Accuracy (%)")
    ax.set_title("Cost vs accuracy (up-left is better)")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "cost_vs_accuracy.png", dpi=120)
    plt.close(fig)

    c = data["calibration"]
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], "--", color="grey", label="perfect")
    pts = [b for b in c["buckets"] if b["n"]]
    ax.plot([b["mean_confidence"] for b in pts], [b["accuracy"] for b in pts], "o-",
            label="neuroroute")  # fmt: skip
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_xlabel("Confidence (bucket mean)")
    ax.set_ylabel("Real accuracy")
    ax.set_title(f"Calibration: {c['status']} (n={c['n']})")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(out / "calibration.png", dpi=120)
    plt.close(fig)


def write_report(run_path: Path, out_dir: Path) -> Path:
    data = build(json.loads(Path(run_path).read_text(encoding="utf-8")), load_config())
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(markdown(data), encoding="utf-8")
    _charts(data, out_dir)
    return out_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Make charts + summary from an eval run JSON.")
    ap.add_argument("run", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="default: <run>-report/ next to it")
    a = ap.parse_args(argv)
    if not a.run.is_file():
        print(f"run file not found: {a.run}", file=sys.stderr)
        return 2
    out = write_report(a.run, a.out or a.run.with_name(f"{a.run.stem}-report"))
    print(f"report written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
