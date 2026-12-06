"""T-06.07 threshold tuning: split guard, offline replay, grid pick, config write-back."""

from __future__ import annotations

import json

import pytest

from neuroroute import tuning
from neuroroute.tuning import (
    SplitLeak,
    build_items,
    check_split,
    current_thresholds,
    pick,
    replay,
    tune,
    write_config,
)


def res(i, conf, correct, esc=0, risk="low", first=None, cost=1.0, toks=(100, 50)):
    det = {"risk": risk}
    if first is not None:
        det["first_score"] = first
    return {
        "item_id": f"q{i}",
        "system": "neuroroute",
        "confidence": conf,
        "correct": correct,
        "escalations": esc,
        "cost_usd_est": cost,
        "tokens_in": toks[0],
        "tokens_out": toks[1],
        "details": det,
    }


def run(results, split="train"):
    return {"name": "toy", "split": split, "results": results}


def test_refuses_test_split_and_leaked_ids():
    with pytest.raises(SplitLeak):
        check_split(run([], split="test"), set())
    with pytest.raises(SplitLeak):
        check_split(run([res(1, 0.9, True)]), {"q1"})
    with pytest.raises(SplitLeak):
        tune(run([res(1, 0.9, True)]), {"q1"}, {"low": 0.7}, {})
    check_split(run([res(1, 0.9, True)]), {"q2"})  # ok


def test_build_items_scores_and_outcomes():
    ladder = {"q1": {"small": "right", "medium": "wrong"}, "q2": {"small": "wrong"}}
    items = build_items(
        run(
            [
                res(1, 0.6, True),  # not escalated: score = confidence, esc outcome from ladder
                res(
                    2, 0.9, True, esc=1, first=0.4
                ),  # escalated: score = first_score, small from ladder
                res(3, 0.8, True, esc=1),  # old run: first score unknown
                res(4, 0.8, None),  # unscored -> skipped
                {**res(5, 0.9, True), "system": "fixed_a"},
            ]
        ),
        ladder,
        price=lambda tin, tout: (tin + tout) / 1000,
    )
    by = {i.id: i for i in items}
    assert set(by) == {"q1", "q2", "q3"}
    assert by["q1"].score == 0.6 and by["q1"].small_right and not by["q1"].esc_right
    assert by["q2"].score == 0.4 and by["q2"].small_right is False and by["q2"].esc_right
    assert by["q3"].score is None and by["q3"].small_right is None
    assert by["q1"].esc_cost == pytest.approx(0.15)


def test_replay_redecides_known_scores_and_keeps_unknown_escalated():
    items = build_items(
        run(
            [
                res(1, 0.6, False),  # small wrong; ladder says medium right
                res(2, 0.9, True, esc=1, first=0.65),  # escalated at 0.7; at 0.6 it wouldn't be
                res(3, 0.9, True, esc=1),  # unknown first score -> always escalated
            ]
        ),
        {"q1": {"medium": "right"}, "q2": {"small": "wrong"}},
        price=lambda a, b: 0.5,
    )
    hi = replay(items, 0.7)
    assert hi["escalation_rate"] == 1.0 and hi["accuracy"] == 1.0
    assert hi["cost_per_item"] == pytest.approx((1.5 + 1 + 1) / 3)
    lo = replay(items, 0.6)  # q1 (0.6) and q2 (0.65) stay on the first plan
    assert lo["escalation_rate"] == pytest.approx(1 / 3, abs=1e-4)
    assert lo["accuracy"] == pytest.approx(1 / 3, abs=1e-4)  # q1 wrong, q2 small wrong, q3 right
    assert lo["cost_per_item"] == pytest.approx((1 + 0.5 + 1) / 3)


def test_pick_cheapest_within_tolerance_of_best():
    rows = [
        {"threshold": 0.5, "accuracy": 0.80, "cost_per_item": 1.0},
        {"threshold": 0.6, "accuracy": 0.85, "cost_per_item": 2.0},
        {"threshold": 0.7, "accuracy": 0.85, "cost_per_item": 3.0},
        {"threshold": 1.0, "accuracy": 0.84, "cost_per_item": 9.0},
    ]
    assert pick(rows, 0.0)["threshold"] == 0.6
    assert pick(rows, 0.05)["threshold"] == 0.5


def test_tune_grid_and_keeps_old_value_when_few_items():
    # 20 low items: small right when score >= 0.6, medium (ladder) always right
    low = [res(i, 0.5 + 0.025 * i, i >= 4) for i in range(20)]
    high = [res(100 + i, 0.5, True, risk="high") for i in range(3)]
    ladder = {f"q{i}": {"medium": "right"} for i in range(20)}
    out = tune(run(low + high), set(), {"low": 0.7, "high": 0.85}, ladder, price=lambda a, b: 0.1)
    assert out["risk"]["high"]["new"] == 0.85 and "kept_because" in out["risk"]["high"]
    lo = out["risk"]["low"]
    assert lo["after"]["accuracy"] == 1.0
    assert lo["new"] == 0.6  # cheapest threshold that still escalates every wrong answer
    assert len(lo["grid"]) == len(tuning.GRID)


def test_write_config_keeps_comments_and_layout():
    text = (
        "# top\nthresholds:\n  low: 0.70   # hand set\n  high: 0.85\n"
        "complexity_cutoffs:\n  medium: 0.35\n"
    )
    out = write_config(text, {"low": 0.55, "high": 0.85}, "tuned")
    assert out.startswith("# top\nthresholds:\n  low: 0.55  # tuned\n  high: 0.85  # tuned\n")
    assert out.endswith("complexity_cutoffs:\n  medium: 0.35\n")
    assert current_thresholds(out) == {"low": 0.55, "high": 0.85}
    with pytest.raises(ValueError):
        write_config(text, {"medium_risk": 0.5}, "x")
    with pytest.raises(ValueError):
        write_config("nothing: 1\n", {"low": 0.5}, "x")


def test_real_config_has_both_thresholds():
    assert set(current_thresholds(tuning.CONFIG.read_text(encoding="utf-8"))) >= {"low", "high"}


def test_cli_refuses_test_run(tmp_path, capsys):
    f = tmp_path / "r.json"
    f.write_text(json.dumps(run([], split="test")), encoding="utf-8")
    assert tuning.main([str(f), "--out", str(tmp_path / "o.json")]) == 2
    assert "refused" in capsys.readouterr().err
    assert not (tmp_path / "o.json").exists()


# --- v2 (D79): Fixed A quality bar, Fixed A outcomes, several runs -------------


def fixed(i, correct, risk="low"):
    return {**res(i, None, correct, risk=risk), "system": "fixed_a"}


def test_pick_uses_quality_bar_and_falls_back_to_best():
    rows = [
        {"threshold": 0.5, "accuracy": 0.80, "cost_per_item": 1.0},
        {"threshold": 0.7, "accuracy": 0.90, "cost_per_item": 2.0},
    ]
    assert pick(rows, 0.0, bar=0.80)["threshold"] == 0.5  # matches Fixed A, cheaper
    assert pick(rows, 0.0, bar=0.95)["threshold"] == 0.7  # nothing reaches it: most accurate


def test_fixed_a_fills_missing_escalation_outcome():
    items = build_items(run([res(1, 0.6, False), fixed(1, True)]), {})
    assert items[0].esc_right is True and len(items) == 1  # fixed_a rows are not items


def test_tune_uses_fixed_a_bar_only_when_it_scored_every_item():
    low = [res(i, 0.5 + 0.025 * i, i >= 4) for i in range(20)]
    ladder = {f"q{i}": {"medium": "right"} for i in range(20)}
    # Fixed A right on 18/20 -> bar 0.9: threshold 0.55 (2 wrong left) is enough
    big = [fixed(i, i >= 2) for i in range(20)]
    out = tune(
        run(low + big), set(), {"low": 0.7}, ladder, price=lambda a, b: 0.1, bar_mode="fixed_a"
    )
    lo = out["risk"]["low"]
    assert lo["quality_bar"] == "fixed_a" and lo["fixed_a_accuracy"] == 0.9
    assert lo["after"]["accuracy"] >= 0.9 and lo["new"] < 0.6
    out = tune(
        run(low + big[:5]), set(), {"low": 0.7}, ladder, price=lambda a, b: 0.1, bar_mode="fixed_a"
    )
    assert out["risk"]["low"]["quality_bar"] == "best_grid"  # Fixed A missing items
    out = tune(run(low + big), set(), {"low": 0.7}, ladder, price=lambda a, b: 0.1)
    assert out["risk"]["low"]["quality_bar"] == "best_grid"  # default keeps best accuracy
    assert out["risk"]["low"]["after"]["accuracy"] == 1.0
    assert out["risk"]["low"]["fixed_a_accuracy"] == 0.9  # still reported


def test_high_risk_tie_takes_the_safest_threshold():
    rows = [
        {"threshold": 0.5, "accuracy": 0.9, "cost_per_item": 1.0},
        {"threshold": 0.8, "accuracy": 0.9, "cost_per_item": 2.0},
        {"threshold": 0.9, "accuracy": 0.8, "cost_per_item": 3.0},
    ]
    assert pick(rows, 0.0, prefer="safety")["threshold"] == 0.8
    assert pick(rows, 0.0)["threshold"] == 0.5


def test_merge_runs_later_row_wins_and_keeps_split():
    a = run([res(1, 0.6, False), res(2, 0.9, True)])
    b = {**run([res(1, 0.8, True)]), "name": "extra"}
    m = tuning.merge_runs([a, b])
    assert m["split"] == "train" and m["name"] == "toy+extra"
    by = {r["item_id"]: r for r in m["results"]}
    assert by["q1"]["correct"] is True and len(by) == 2
    assert tuning.merge_runs([a, run([], split="test")])["split"] == "mixed"


def test_cli_reads_several_runs_and_refuses_any_bad_one(tmp_path):
    good, bad = tmp_path / "a.json", tmp_path / "b.json"
    good.write_text(json.dumps(run([res(1, 0.9, True)])), encoding="utf-8")
    bad.write_text(json.dumps(run([], split="test")), encoding="utf-8")
    assert tuning.main([str(good), str(bad), "--out", str(tmp_path / "o.json")]) == 2
    assert tuning.main([str(good), str(good), "--out", str(tmp_path / "o.json")]) == 0
    assert json.loads((tmp_path / "o.json").read_text(encoding="utf-8"))["run"] == "toy+toy"
