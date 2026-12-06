"""Data layer of the estimator fine-tune (T-07.02): pure Python, no torch."""

import json

import pytest
from neuroroute.evalset import split_for

from nr_train import data


def _row(id_, text="what is 2+2?", **labels):
    base = {
        "difficulty": "easy",
        "needs_retrieval": False,
        "needs_tool": "none",
        "risk": "low",
        "task": "qa",
    }
    base.update(labels)
    return {"id": id_, "app_id": "venturexr_tutor", "text": text, "labels": base}


def _train_ids(n, prefix="t"):
    """n ids that land in the train split (the loader refuses test ids)."""
    out, i = [], 0
    while len(out) < n:
        if split_for(f"{prefix}-{i}") == "train":
            out.append(f"{prefix}-{i}")
        i += 1
    return out


def _test_id():
    i = 0
    while split_for(f"x-{i}") != "test":
        i += 1
    return f"x-{i}"


# --- heads ----------------------------------------------------------------------


def test_heads_match_task_profile_vocab():
    assert data.HEADS["difficulty"] == ["easy", "medium", "hard"]
    assert data.HEADS["risk"] == ["low", "high"]
    assert data.HEADS["needs_retrieval"] == [False, True]
    assert data.HEADS["needs_tool"] == ["none", "calculator", "web_search", "clock"]
    assert set(data.HEADS["task"]) == {
        "qa",
        "calc",
        "summarize",
        "code",
        "vision_qa",
        "doc_qa",
        "chat",
    }


# --- loading ----------------------------------------------------------------------


def test_load_rows_reads_jsonl(tmp_path):
    ids = _train_ids(2)
    p = tmp_path / "labels.jsonl"
    p.write_text("\n".join(json.dumps(_row(i)) for i in ids) + "\n", encoding="utf-8")
    rows = data.load_rows(p)
    assert [r["id"] for r in rows] == ids


def test_load_rows_refuses_test_split_ids(tmp_path):
    p = tmp_path / "labels.jsonl"
    p.write_text(json.dumps(_row(_test_id())) + "\n", encoding="utf-8")
    with pytest.raises(data.LeakError):
        data.load_rows(p)


def test_load_rows_refuses_unknown_class(tmp_path):
    p = tmp_path / "labels.jsonl"
    p.write_text(json.dumps(_row(_train_ids(1)[0], needs_tool="teleport")) + "\n")
    with pytest.raises(ValueError, match="teleport"):
        data.load_rows(p)


# --- label encoding ---------------------------------------------------------------


def test_encode_labels_gives_class_index_per_head():
    enc = data.encode_labels(_row("a", difficulty="hard", needs_tool="clock", risk="high"))
    assert enc["difficulty"] == 2
    assert enc["needs_tool"] == 3
    assert enc["risk"] == 1
    assert enc["needs_retrieval"] == 0


def test_null_difficulty_is_masked():
    enc = data.encode_labels(_row("a", difficulty=None))
    assert enc["difficulty"] == data.IGNORE


# --- held-out split -----------------------------------------------------------------


def test_holdout_is_deterministic_and_disjoint():
    rows = [_row(i) for i in _train_ids(50)]
    a_train, a_val = data.split_holdout(rows, frac=0.2)
    b_train, b_val = data.split_holdout(list(reversed(rows)), frac=0.2)
    assert [r["id"] for r in a_val] == [r["id"] for r in b_val]
    assert {r["id"] for r in a_train}.isdisjoint({r["id"] for r in a_val})
    assert len(a_train) + len(a_val) == 50


def test_holdout_is_stratified_by_difficulty():
    ids = _train_ids(50)
    rows = [_row(i, difficulty="hard" if n < 10 else "easy") for n, i in enumerate(ids)]
    _, val = data.split_holdout(rows, frac=0.2)
    assert sum(r["labels"]["difficulty"] == "hard" for r in val) == 2
    assert sum(r["labels"]["difficulty"] == "easy" for r in val) == 8


def test_holdout_keeps_rare_class_in_train():
    """A class with one row stays in train (the model must see it at least once)."""
    ids = _train_ids(10)
    rows = [_row(i, difficulty="medium" if n == 0 else "easy") for n, i in enumerate(ids)]
    train, _ = data.split_holdout(rows, frac=0.2)
    assert any(r["labels"]["difficulty"] == "medium" for r in train)


# --- class weights -----------------------------------------------------------------


def test_class_weights_balance_rare_classes():
    rows = [_row(str(i), difficulty="easy") for i in range(8)] + [
        _row("m1", difficulty="medium"),
        _row("m2", difficulty="medium"),
    ]
    w = data.class_weights(rows, "difficulty")
    # balanced: n / (k_present * count) -> easy 10/(2*8), medium 10/(2*2), hard absent -> 0
    assert w == pytest.approx([0.625, 2.5, 0.0])


def test_class_weights_skip_masked_rows():
    rows = [_row("a", difficulty="easy"), _row("b", difficulty=None)]
    assert data.class_weights(rows, "difficulty") == pytest.approx([1.0, 0.0, 0.0])


# --- metrics ------------------------------------------------------------------------


def test_metrics_accuracy_and_macro_f1():
    m = data.metrics(["easy", "easy", "hard", "hard"], ["easy", "hard", "hard", "hard"])
    assert m["n"] == 4
    assert m["accuracy"] == pytest.approx(0.75)
    # easy: p=1 r=.5 f1=.667 ; hard: p=.667 r=1 f1=.8 -> macro .733
    assert m["macro_f1"] == pytest.approx((2 / 3 + 0.8) / 2)


def test_metrics_skip_masked_truth():
    m = data.metrics(["easy", None], ["easy", "hard"])
    assert m["n"] == 1
    assert m["accuracy"] == 1.0


def test_metrics_empty_is_none():
    assert data.metrics([], []) == {"n": 0, "accuracy": None, "macro_f1": None}


# --- rules baseline -----------------------------------------------------------------


def test_rules_baseline_predicts_every_head():
    rows = [_row("a", text="What is 15 percent of 240?"), _row("b", text="hi")]
    preds = data.rules_predictions(rows)
    assert set(preds) == set(data.HEADS)
    assert preds["task"] == ["calc", "chat"]
    assert preds["needs_tool"][0] == "calculator"
    assert all(len(v) == 2 for v in preds.values())


def test_load_rows_merges_several_files(tmp_path):
    a, b = _train_ids(2)
    p1, p2 = tmp_path / "1.jsonl", tmp_path / "2.jsonl"
    p1.write_text(json.dumps(_row(a)) + "\n", encoding="utf-8")
    p2.write_text(json.dumps(_row(b)) + "\n", encoding="utf-8")
    assert [r["id"] for r in data.load_rows([p1, p2])] == [a, b]


def test_load_rows_refuses_duplicate_ids(tmp_path):
    (a,) = _train_ids(1)
    p1, p2 = tmp_path / "1.jsonl", tmp_path / "2.jsonl"
    for p in (p1, p2):
        p.write_text(json.dumps(_row(a)) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        data.load_rows([p1, p2])
