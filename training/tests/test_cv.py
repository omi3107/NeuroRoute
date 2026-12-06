"""Fairer evaluation (T-07.02 v2): k-fold CV, early-stopping slice, calibration."""

import math

import numpy as np
import pytest
from test_train_smoke import _rows

from nr_train import calib, cv, data


def _drow(id_, difficulty):
    return {
        "id": id_,
        "app_id": "venturexr_tutor",
        "text": "hi",
        "labels": {
            "difficulty": difficulty,
            "needs_retrieval": False,
            "needs_tool": "none",
            "risk": "low",
            "task": "qa",
        },
    }


# --- folds -----------------------------------------------------------------------


def test_kfold_tests_every_row_once():
    rows = [_drow(f"r{i}", "easy") for i in range(23)]
    folds = data.stratified_kfold(rows, k=5)
    assert len(folds) == 5
    tested = [r["id"] for _, test in folds for r in test]
    assert sorted(tested) == sorted(r["id"] for r in rows)
    for train, test in folds:
        assert {r["id"] for r in train}.isdisjoint({r["id"] for r in test})
        assert len(train) + len(test) == 23


def test_kfold_is_stratified_and_balanced():
    rows = [_drow(f"e{i}", "easy") for i in range(40)] + [_drow(f"h{i}", "hard") for i in range(10)]
    folds = data.stratified_kfold(rows, k=5)
    for _, test in folds:
        assert len(test) == 10
        assert sum(r["labels"]["difficulty"] == "hard" for r in test) == 2


def test_kfold_is_deterministic():
    rows = [_drow(f"r{i}", "easy" if i % 3 else "hard") for i in range(30)]
    a = data.stratified_kfold(rows, k=5)
    b = data.stratified_kfold(list(reversed(rows)), k=5)
    assert [[r["id"] for r in t] for _, t in a] == [[r["id"] for r in t] for _, t in b]


# --- weights ---------------------------------------------------------------------


def test_sqrt_class_weights():
    rows = [_drow(str(i), "easy") for i in range(8)] + [_drow("m", "medium")] * 2
    w = data.class_weights(rows, "difficulty", power=0.5)
    assert w == pytest.approx([0.625**0.5, 2.5**0.5, 0.0])


# --- per-class report ------------------------------------------------------------


def test_per_class_f1_and_confusion():
    truth = ["easy", "easy", "medium", "hard", None]
    pred = ["easy", "medium", "medium", "easy", "hard"]
    classes = ["easy", "medium", "hard"]
    f1 = data.per_class_f1(truth, pred, classes)
    assert f1["easy"] == pytest.approx(0.5)  # tp1 fp1 fn1 -> 2/(2+1+1)
    assert f1["medium"] == pytest.approx(2 / 3)  # tp1 fp1 fn0
    assert f1["hard"] == 0.0
    # rows = truth, cols = prediction; null truth skipped
    assert data.confusion(truth, pred, classes) == [[1, 1, 0], [0, 1, 0], [1, 0, 0]]


# --- calibration -----------------------------------------------------------------


def test_temperature_cools_overconfident_logits():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 200)
    # right only 70% of the time but ~certain every time -> T must be > 1
    right = rng.random(200) < 0.7
    pred = np.where(right, y, 1 - y)
    logits = np.zeros((200, 2))
    logits[np.arange(200), pred] = 8.0
    t = calib.fit_temperature(logits, y)
    assert t > 1.5
    assert calib.nll(logits / t, y) < calib.nll(logits, y)


def test_temperature_ignores_masked_and_defaults_to_one():
    logits = np.array([[2.0, 0.0]])
    assert calib.fit_temperature(logits, np.array([data.IGNORE])) == 1.0


def test_ece_zero_when_confidence_matches_accuracy():
    probs = np.array([[1.0, 0.0], [0.0, 1.0]])
    assert calib.ece(probs, np.array([0, 1])) == 0.0
    assert calib.ece(probs, np.array([1, 0])) == pytest.approx(1.0)


# --- cross-validation on a tiny model ------------------------------------------------


@pytest.fixture
def tiny_cv(tiny):
    import torch
    from transformers import ModernBertModel

    tokenizer, enc = tiny

    def make_encoder():
        torch.manual_seed(123)
        return ModernBertModel(enc.config)

    return tokenizer, make_encoder


CFG = {"lr": 5e-5, "weighting": "balanced", "epochs": 2, "max_steps": 2, "max_len": 16}


def test_cv_never_trains_or_stops_on_test_rows(tiny_cv):
    tokenizer, make_encoder = tiny_cv
    rows = _rows(25)
    seen = []
    res = cv.cross_validate(
        rows, tokenizer, make_encoder, CFG, k=5, seeds=[0], device="cpu", on_fold=seen.append
    )
    assert len(seen) == 5
    for f in seen:
        test = set(f["test_ids"])
        assert test.isdisjoint(f["train_ids"])
        assert test.isdisjoint(f["es_ids"])
    assert sorted(i for f in seen for i in f["test_ids"]) == sorted(r["id"] for r in rows)
    assert len(res["oof"][0]["difficulty"]) == 25


def test_cv_report_has_mean_spread_rules_and_calibration(tiny_cv):
    tokenizer, make_encoder = tiny_cv
    res = cv.cross_validate(
        _rows(25), tokenizer, make_encoder, CFG, k=5, seeds=[0, 1], device="cpu"
    )
    for h in data.HEADS:
        s = res["summary"][h]
        assert {"accuracy", "macro_f1", "macro_f1_std"} <= set(s)
        assert 0 <= s["accuracy"] <= 1
        assert s["macro_f1_std"] >= 0
        assert {"ece_raw", "ece_calibrated"} <= set(s)
    assert len(res["oof"]) == 2
    d = res["difficulty_detail"]
    assert set(d["per_class_f1"]) == {"easy", "medium", "hard"}
    assert len(d["confusion"]) == 3


def test_rules_cv_uses_same_folds():
    rows = _rows(25)
    folds = data.stratified_kfold(rows, k=5)
    r = cv.rules_cv(rows, folds)
    assert set(r["summary"]) == set(data.HEADS)
    assert r["summary"]["task"]["n_folds"] == 5
    assert not math.isnan(r["summary"]["task"]["macro_f1"])


def test_comparison_table_rows_per_head():
    fake = {h: {"accuracy": 0.5, "macro_f1": 0.4, "macro_f1_std": 0.1} for h in data.HEADS}
    t = cv.comparison(new=fake, old=fake, rules=fake)
    assert set(t) == set(data.HEADS)
    assert set(t["task"]) == {"new", "old", "rules"}
