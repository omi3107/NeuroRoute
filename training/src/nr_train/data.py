"""Data layer for the estimator fine-tune (T-07.02). Pure Python, no torch.

Reads the T-07.01 label file, turns labels into class indexes per head, makes a
deterministic held-out split, computes class weights (88% of rows are "easy",
D66) and the metrics the model is judged on, and the rules-layer baseline it
must beat.
"""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import get_args

from neuroroute.evalset import split_for
from neuroroute.pipeline.types import TaskProfile

IGNORE = -100  # label index for "unknown": masked out of the loss (torch default)


def _vocab(field: str) -> list:
    return list(get_args(TaskProfile.model_fields[field].annotation))


# Head order is fixed: the trained model and the ONNX wrapper (T-07.03) share it.
HEADS: dict[str, list] = {
    "difficulty": _vocab("difficulty"),
    "risk": _vocab("risk"),
    "needs_retrieval": [False, True],
    "needs_tool": _vocab("needs_tool"),
    "task": _vocab("task"),
}


class LeakError(Exception):
    """A test-split item is in the training file."""


def load_rows(paths: Path | str | list) -> list[dict]:
    """Label rows from one or more T-07.01 JSONL files.

    Refuses test ids, unknown classes and an id that appears twice."""
    if isinstance(paths, str | Path):
        paths = [paths]
    lines = [x for p in paths for x in Path(p).read_text(encoding="utf-8").splitlines()]
    rows, seen = [], set()
    for line in lines:
        if not line.strip():
            continue
        row = json.loads(line)
        if row["id"] in seen:
            raise ValueError(f"duplicate id {row['id']}")
        seen.add(row["id"])
        if split_for(row["id"]) != "train":
            raise LeakError(f"{row['id']} is a test-split item")
        for head, classes in HEADS.items():
            value = row["labels"].get(head)
            if value is not None and value not in classes:
                raise ValueError(f"{row['id']}: {head}={value!r} not in {classes}")
        rows.append(row)
    return rows


def encode_labels(row: dict) -> dict[str, int]:
    """Class index per head; IGNORE where the label is unknown (null)."""
    out = {}
    for head, classes in HEADS.items():
        value = row["labels"].get(head)
        out[head] = IGNORE if value is None else classes.index(value)
    return out


def _hash(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def split_holdout(rows: list[dict], frac: float = 0.2) -> tuple[list[dict], list[dict]]:
    """Held-out part of the train split, stratified by difficulty.

    Deterministic (order by id hash, not RNG or file order). Each class gives
    round(count * frac) rows to held-out, but always keeps one in train.
    """
    by_class: dict[object, list[dict]] = {}
    for r in sorted(rows, key=lambda r: _hash(r["id"])):
        by_class.setdefault(r["labels"].get("difficulty"), []).append(r)
    train, val = [], []
    for group in by_class.values():
        k = min(round(len(group) * frac), len(group) - 1)
        val += group[:k]
        train += group[k:]
    key = lambda r: r["id"]  # noqa: E731
    return sorted(train, key=key), sorted(val, key=key)


def class_weights(rows: list[dict], head: str, power: float = 1.0) -> list[float]:
    """Balanced weights (n / (k * count)) ** power over classes present; absent get 0.

    power 1 = balanced, 0.5 = sqrt-balanced (milder), 0 = all ones (no weighting).
    """
    counts = Counter(r["labels"].get(head) for r in rows)
    counts.pop(None, None)
    n, k = sum(counts.values()), len(counts)
    return [(n / (k * counts[c])) ** power if counts.get(c) else 0.0 for c in HEADS[head]]


def stratified_kfold(rows: list[dict], k: int = 5) -> list[tuple[list[dict], list[dict]]]:
    """k (train, test) folds; every row is tested once. Stratified by difficulty.

    Deterministic: rows are ordered by class then id hash and dealt round-robin,
    so fold sizes differ by at most one and each class spreads evenly.
    """
    by_class: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: _hash(r["id"])):
        by_class.setdefault(str(r["labels"].get("difficulty")), []).append(r)
    buckets: list[list[dict]] = [[] for _ in range(k)]
    i = 0
    for cls in sorted(by_class):
        for r in by_class[cls]:
            buckets[i % k].append(r)
            i += 1
    key = lambda r: r["id"]  # noqa: E731
    folds = []
    for f in range(k):
        test = sorted(buckets[f], key=key)
        train = sorted((r for g, b in enumerate(buckets) if g != f for r in b), key=key)
        folds.append((train, test))
    return folds


def metrics(truth: list, pred: list) -> dict:
    """Accuracy and macro-F1 over classes seen in truth or prediction. Null truth skipped."""
    pairs = [(t, p) for t, p in zip(truth, pred, strict=True) if t is not None]
    if not pairs:
        return {"n": 0, "accuracy": None, "macro_f1": None}
    classes = {t for t, _ in pairs} | {p for _, p in pairs}
    f1s = []
    for c in classes:
        tp = sum(t == c and p == c for t, p in pairs)
        fp = sum(t != c and p == c for t, p in pairs)
        fn = sum(t == c and p != c for t, p in pairs)
        f1s.append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    return {
        "n": len(pairs),
        "accuracy": sum(t == p for t, p in pairs) / len(pairs),
        "macro_f1": sum(f1s) / len(f1s),
    }


def per_class_f1(truth: list, pred: list, classes: list) -> dict:
    """F1 for each class (null truth skipped)."""
    pairs = [(t, p) for t, p in zip(truth, pred, strict=True) if t is not None]
    out = {}
    for c in classes:
        tp = sum(t == c and p == c for t, p in pairs)
        fp = sum(t != c and p == c for t, p in pairs)
        fn = sum(t == c and p != c for t, p in pairs)
        out[c] = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return out


def confusion(truth: list, pred: list, classes: list) -> list[list[int]]:
    """Counts: row = true class, column = predicted class (null truth skipped)."""
    m = [[0] * len(classes) for _ in classes]
    for t, p in zip(truth, pred, strict=True):
        if t is not None:
            m[classes.index(t)][classes.index(p)] += 1
    return m


def rules_predictions(rows: list[dict]) -> dict[str, list]:
    """What the rules layer alone says for each head (the baseline to beat)."""
    from neuroroute.config import load_config
    from neuroroute.pipeline.estimator import rules_profile
    from neuroroute.pipeline.types import NormalizedRequest

    config = load_config()
    out: dict[str, list] = {h: [] for h in HEADS}
    for r in rows:
        req = NormalizedRequest(app_id=r["app_id"], text=r["text"], length=len(r["text"]))
        profile = rules_profile(req, config)
        for h in HEADS:
            out[h].append(getattr(profile, h))
    return out
