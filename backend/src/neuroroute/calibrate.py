"""Fit the confidence calibration map from a TRAIN-split eval run (D64).

    uv run python -m neuroroute.calibrate ../eval/results/train1.json

Uses only neuroroute's scored, error-free answers on train items, run with no
calibration (raw scores). Prints the `calibration:` block for the config and the
train ECE before/after. The test split stays untouched for the report.
"""

import argparse
import json
import sys
from pathlib import Path

from neuroroute.evalreport import calibration as ece_report
from neuroroute.evalrun import ItemResult
from neuroroute.evalset import split_for
from neuroroute.pipeline.calibration import apply, fit_isotonic

MIN_POINTS = 30


def train_pairs(run: dict) -> list[tuple[float, bool]]:
    if run.get("calibration"):
        raise ValueError("run used a calibration map; fit only on a raw-score run")
    return [
        (r["confidence"], bool(r["correct"]))
        for r in run.get("results", [])
        if r["system"] == "neuroroute"
        and r["confidence"] is not None
        and r["correct"] is not None
        and r["error"] is None
        and split_for(r["item_id"]) == "train"
    ]


def _ece(pairs: list[tuple[float, bool]]) -> float | None:
    """Same bucketed ECE as the report, computed on train pairs."""
    rows = [
        ItemResult(item_id=f"x{i}", system="neuroroute", confidence=c, correct=ok)
        for i, (c, ok) in enumerate(pairs)
    ]
    return ece_report(rows, split=None)["ece"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Fit confidence calibration on a train run.")
    ap.add_argument("run", type=Path)
    a = ap.parse_args(argv)
    if not a.run.is_file():
        print(f"run file not found: {a.run}", file=sys.stderr)
        return 2
    run = json.loads(a.run.read_text(encoding="utf-8"))
    try:
        pairs = train_pairs(run)
        points = fit_isotonic(pairs, min_points=MIN_POINTS)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    after = [(apply(points, c), ok) for c, ok in pairs]
    print(f"# {len(pairs)} train answers; ECE raw {_ece(pairs)} -> calibrated {_ece(after)}")
    print("calibration:")
    print(f"  fitted_on: {run.get('name', a.run.stem)}")
    print("  points: [" + ", ".join(f"[{x}, {y}]" for x, y in points) + "]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
