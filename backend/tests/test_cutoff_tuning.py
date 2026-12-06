"""T-06.07 v3: complexity cut-off tuning (offline, toy data, no quota)."""

from __future__ import annotations

import pytest

from neuroroute import cutoff_tuning as ct
from neuroroute.tuning import CONFIG, SplitLeak

PRICE = [1.0, 2.0, 10.0]


def oof(scores):
    return {"scores": {i: {"score": s} for i, s in scores.items()}}


def test_first_right_follows_ladder():
    assert ct.first_right({"small": "right"}) == 0
    assert ct.first_right({"small": "wrong", "medium": "right"}) == 1
    assert ct.first_right({"small": "wrong", "medium": "wrong", "large": "wrong"}) is None


def test_replay_routes_by_cutoffs_and_counts_caught_escalations():
    rows = [(0.1, 0), (0.5, 1), (0.9, 2)]
    r = ct.replay(rows, 0.35, 0.7, 0.0, PRICE)
    assert r["accuracy"] == 1.0 and r["tier_mix"] == {"small": 1, "medium": 1, "large": 1}
    assert r["cost_per_item"] == pytest.approx(13 / 3)
    # everything on small, p=0.5: item 2 reaches medium half the time; item 3
    # needs large: 0.5 to medium (wrong), 0.25 to large (right)
    r = ct.replay(rows, 0.95, 0.99, 0.5, PRICE)
    assert r["accuracy"] == pytest.approx((1 + 0.5 + 0.25) / 3, abs=1e-4)
    assert r["cost_per_item"] == pytest.approx((1 + (1 + 1) + (1 + 1 + 2.5)) / 3)


def test_tune_picks_most_accurate_then_cheapest_and_keeps_current_on_tie():
    ladder = {"a": {"small": "right"}, "b": {"small": "wrong", "medium": "right"}}
    out = ct.tune_cutoffs(
        oof({"a": 0.1, "b": 0.3}), ladder, set(), {"medium": 0.35, "large": 0.7}, 0.0, PRICE, 1.0
    )
    assert out["after"]["accuracy"] == 1.0
    assert out["new"]["medium"] <= 0.3 < 0.35  # b must reach medium; a stays small
    same = ct.tune_cutoffs(
        oof({"a": 0.1, "b": 0.5}), ladder, set(), {"medium": 0.35, "large": 0.7}, 0.0, PRICE
    )
    assert same["new"] == {"medium": 0.35, "large": 0.7}  # already best: unchanged


def test_refuses_test_ids():
    with pytest.raises(SplitLeak):
        ct.tune_cutoffs(oof({"t1": 0.2}), {"t1": {"small": "right"}}, {"t1"}, {}, 0.0, PRICE)


def test_write_cutoffs_keeps_layout():
    text = "a: 1\ncomplexity_cutoffs:\n  medium: 0.35   # x\n  large: 0.70    # y\n\nb: 2\n"
    out = ct.write_cutoffs(text, {"medium": 0.3, "large": 0.75}, "tuned")
    assert ct.current_cutoffs(out) == {"medium": 0.3, "large": 0.75}
    assert out.startswith("a: 1\ncomplexity_cutoffs:\n  medium: 0.30") and out.endswith("\nb: 2\n")


def test_real_config_has_both_cutoffs():
    assert set(ct.current_cutoffs(CONFIG.read_text(encoding="utf-8"))) == {"medium", "large"}


def test_cost_cap_limits_the_pick():
    # b is only right on medium (price 2 vs 1): reaching it costs +50%
    ladder = {"a": {"small": "right"}, "b": {"small": "wrong", "medium": "right"}}
    args = (oof({"a": 0.1, "b": 0.3}), ladder, set(), {"medium": 0.35, "large": 0.7}, 0.0, PRICE)
    assert ct.tune_cutoffs(*args, max_cost_rise=0.02)["new"] == {"medium": 0.35, "large": 0.7}
    out = ct.tune_cutoffs(*args, max_cost_rise=1.0)
    assert out["new"]["medium"] <= 0.3 and out["frontier"][-1]["accuracy"] == 1.0


def test_escalation_keeps_going_up_to_large():
    # small and medium wrong, large right; every wrong answer caught (p=1)
    r = ct.replay([(0.1, 2)], 0.35, 0.7, 1.0, PRICE)
    assert r["accuracy"] == 1.0 and r["cost_per_item"] == pytest.approx(13.0)
    half = ct.replay([(0.1, 2)], 0.35, 0.7, 0.5, PRICE)  # 0.5 * 0.5 reaches large
    assert half["accuracy"] == pytest.approx(0.25) and half["cost_per_item"] == pytest.approx(
        1 + 0.5 * 2 + 0.25 * 10
    )
    unsolved = ct.replay([(0.9, None)], 0.35, 0.7, 1.0, PRICE)  # large, no higher tier
    assert unsolved["accuracy"] == 0.0 and unsolved["cost_per_item"] == 10.0


def test_score_on_a_cutoff_goes_to_the_higher_tier():
    assert ct.tier_for(0.35, 0.35, 0.7) == 1 and ct.tier_for(0.7, 0.35, 0.7) == 2
    assert ct.tier_for(0.3499, 0.35, 0.7) == 0


def test_empty_or_unlabelled_scores_refused_and_missing_ladder_counted():
    cur = {"medium": 0.35, "large": 0.7}
    with pytest.raises(ValueError):
        ct.tune_cutoffs({"scores": {}}, {}, set(), cur, 0.0, PRICE)
    with pytest.raises(ValueError):
        ct.tune_cutoffs(oof({"x": 0.2}), {}, set(), cur, 0.0, PRICE)
    out = ct.tune_cutoffs(
        oof({"a": 0.1, "x": 0.2}), {"a": {"small": "right"}}, set(), cur, 0, PRICE
    )
    assert out["items"] == 1 and out["no_ladder_verdict"] == 1


def test_grid_never_has_large_at_or_below_medium():
    out = ct.tune_cutoffs(
        oof({"a": 0.1}), {"a": {"small": "right"}}, set(), {"medium": 0.35, "large": 0.7}, 0, PRICE
    )
    assert all(r["large"] > r["medium"] for r in out["grid"])


def test_current_cutoffs_needs_both_keys_and_block():
    with pytest.raises(ValueError):
        ct.current_cutoffs("complexity_cutoffs:\n  medium: 0.35\n")
    with pytest.raises(ValueError):
        ct.current_cutoffs("thresholds:\n  low: 0.7\n")
    with pytest.raises(ValueError):
        ct.write_cutoffs("complexity_cutoffs:\n  medium: 0.35\n", {"large": 0.6}, "x")


def test_write_cutoffs_keeps_crlf_and_block_at_end_of_file():
    text = "complexity_cutoffs:\r\n  medium: 0.35\r\n  large: 0.70"  # no final newline
    out = ct.write_cutoffs(text, {"medium": 0.3, "large": 0.6}, "t")
    assert out.count("\r\n") == 2 and "\n" not in out.replace("\r\n", "")
    assert ct.current_cutoffs(out) == {"medium": 0.3, "large": 0.6}


def test_written_real_config_still_loads(tmp_path):
    from neuroroute.config import load_config

    text = ct.write_cutoffs(CONFIG.read_text(encoding="utf-8"), {"medium": 0.3, "large": 0.6}, "t")
    f = tmp_path / "c.yaml"
    f.write_text(text, encoding="utf-8")
    c = load_config(f)
    assert (c.complexity_cutoffs.medium, c.complexity_cutoffs.large) == (0.3, 0.6)


def test_p_catch_with_no_wrong_answers_is_zero():
    run = {"split": "train", "results": []}
    assert ct.p_catch(run, {"low": 0.7}, {}) == {"n_wrong": 0, "caught": 0, "p": 0.0}
