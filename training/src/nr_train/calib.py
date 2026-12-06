"""Probability calibration (temperature scaling) and expected calibration error.

Pure numpy. A temperature T > 1 softens over-confident logits; it never changes
the argmax, only how sure the head says it is. T-07.03 uses that confidence to
decide when to call the LLM judge, so it must mean something.
"""

import numpy as np

from nr_train.data import IGNORE

GRID = np.round(np.arange(0.25, 10.01, 0.05), 2)


def softmax(logits: np.ndarray) -> np.ndarray:
    z = logits - logits.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def nll(logits: np.ndarray, y: np.ndarray) -> float:
    """Mean negative log-likelihood over rows with a known label."""
    keep = y != IGNORE
    if not keep.any():
        return 0.0
    p = softmax(logits[keep])[np.arange(keep.sum()), y[keep]]
    return float(-np.log(np.clip(p, 1e-12, None)).mean())


def fit_temperature(logits: np.ndarray, y: np.ndarray) -> float:
    """Temperature with the lowest NLL on a grid; 1.0 when no label is known."""
    logits, y = np.asarray(logits, float), np.asarray(y)
    if not (y != IGNORE).any():
        return 1.0
    return float(min(GRID, key=lambda t: nll(logits / t, y)))


def ece(probs: np.ndarray, y: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error: |confidence - accuracy| averaged over bins."""
    probs, y = np.asarray(probs, float), np.asarray(y)
    keep = y != IGNORE
    probs, y = probs[keep], y[keep]
    if not len(y):
        return 0.0
    conf, pred = probs.max(axis=1), probs.argmax(axis=1)
    right = pred == y
    edges = np.linspace(0, 1, bins + 1)
    total = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        in_bin = (conf > lo) & (conf <= hi) if lo > 0 else (conf >= lo) & (conf <= hi)
        if in_bin.any():
            total += in_bin.mean() * abs(conf[in_bin].mean() - right[in_bin].mean())
    return float(total)
