"""T-06.07 v3: out-of-fold difficulty scores for cut-off tuning."""

import numpy as np
import pytest

from nr_train import cv, data


def test_oof_scores_average_seeds_and_use_expected_difficulty():
    classes = data.HEADS["difficulty"]
    rows = [{"id": "a"}, {"id": "b"}]

    def probs(**by_class):
        return [by_class.get(c, 0.0) for c in classes]

    seed0 = np.array([probs(easy=1.0), probs(hard=1.0)])
    seed1 = np.array([probs(medium=1.0), probs(hard=1.0)])
    out = cv.oof_scores(rows, [seed0, seed1])
    assert out["a"]["probs"]["easy"] == pytest.approx(0.5)
    assert out["a"]["score"] == pytest.approx(0.25)  # 0.5 * p(medium 0.5)
    assert out["b"]["score"] == pytest.approx(1.0)


def test_oof_scores_row_count_must_match():
    with pytest.raises(ValueError):
        cv.oof_scores([{"id": "a"}], [np.ones((2, len(data.HEADS["difficulty"])))])
