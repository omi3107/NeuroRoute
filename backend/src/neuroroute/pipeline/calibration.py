"""Confidence calibration (D64): isotonic regression fitted on the TRAIN split.

The raw confidence is a weighted mix of signals, not a probability. Isotonic
regression (pool-adjacent-violators) maps raw score -> observed accuracy with a
non-decreasing step curve; we keep one knot per pooled block (its mean raw score,
its accuracy) and interpolate linearly between knots. Fitted offline by
`python -m neuroroute.calibrate <train run>.json`, stored in config, checked on
the test split by the eval report (ECE).
"""

from collections.abc import Sequence

Point = tuple[float, float]


def fit_isotonic(pairs: Sequence[tuple[float, bool]], min_points: int = 2) -> list[Point]:
    """(raw score, was correct) pairs -> knots [(raw, accuracy)], x ascending."""
    if len(pairs) < min_points:
        raise ValueError(f"need at least {min_points} scored answers to fit, got {len(pairs)}")
    # one block per distinct raw score: [sum_x, sum_y, n]
    by_x: dict[float, list[float]] = {}
    for x, ok in pairs:
        b = by_x.setdefault(float(x), [0.0, 0.0, 0])
        b[0] += x
        b[1] += 1.0 if ok else 0.0
        b[2] += 1
    blocks = [by_x[x] for x in sorted(by_x)]
    pooled: list[list[float]] = []
    for b in blocks:
        pooled.append(list(b))
        # merge while the previous block is more accurate than this one
        while len(pooled) > 1 and pooled[-2][1] / pooled[-2][2] > pooled[-1][1] / pooled[-1][2]:
            last = pooled.pop()
            for i in range(3):
                pooled[-1][i] += last[i]
    return [(round(sx / n, 4), round(sy / n, 4)) for sx, sy, n in pooled]


def apply(points: Sequence[Point], raw: float) -> float:
    """Calibrated score for `raw`; identity if there is no map."""
    if not points:
        return raw
    if raw <= points[0][0]:
        return points[0][1]
    if raw >= points[-1][0]:
        return points[-1][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if x0 <= raw <= x1:
            return round(y0 + (y1 - y0) * (raw - x0) / (x1 - x0), 4) if x1 > x0 else y1
    return raw  # unreachable for sorted points
