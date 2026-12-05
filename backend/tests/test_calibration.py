"""D64: calibration map fitted on the TRAIN split (isotonic regression), applied to
the confidence score, so "0.8" means "right about 80% of the time" and pass marks
compare against real accuracy. Run #1 had ECE 0.30 (not calibrated)."""

import pytest

from neuroroute.config import Calibration
from neuroroute.pipeline.calibration import apply, fit_isotonic
from neuroroute.pipeline.confidence import ConfidenceChecker
from neuroroute.providers.registry import fake_registry
from tests.test_confidence import LITE, MEDIUM_PROFILE, _gen_step


def test_isotonic_fit_is_monotone_and_matches_bucket_accuracy():
    # raw 0.9 is right only half the time; raw 0.3 never
    pairs = [(0.9, True), (0.9, False), (0.9, True), (0.9, False), (0.3, False), (0.3, False)]
    pts = fit_isotonic(pairs)
    assert pts == [(0.3, 0.0), (0.9, 0.5)]
    assert apply(pts, 0.9) == 0.5 and apply(pts, 0.6) == pytest.approx(0.25)


def test_violations_are_pooled():
    # higher raw score but lower accuracy -> the two groups are merged
    pairs = [(0.2, True), (0.2, True), (0.8, False), (0.8, True)]
    pts = fit_isotonic(pairs)
    ys = [y for _, y in pts]
    assert ys == sorted(ys)
    assert apply(pts, 0.2) == apply(pts, 0.8) == pytest.approx(0.75)


def test_apply_clamps_outside_the_fitted_range():
    pts = [(0.3, 0.1), (0.9, 0.8)]
    assert apply(pts, 0.0) == 0.1 and apply(pts, 1.0) == 0.8


def test_apply_without_map_is_identity():
    assert apply([], 0.42) == 0.42


@pytest.mark.parametrize("bad", [[], [(0.5, True)]])
def test_fit_needs_enough_points(bad):
    with pytest.raises(ValueError):
        fit_isotonic(bad, min_points=2) if bad else fit_isotonic(bad)


def test_config_rejects_non_monotone_map():
    with pytest.raises(ValueError):
        Calibration(fitted_on="x", points=[(0.2, 0.6), (0.8, 0.3)])
    with pytest.raises(ValueError):
        Calibration(fitted_on="x", points=[(0.8, 0.3), (0.2, 0.1)])  # x not sorted


async def test_checker_reports_calibrated_score_and_keeps_raw(config):
    medium = config.tiers["medium"]
    cal = Calibration(fitted_on="train-test", points=[(0.0, 0.0), (1.0, 0.6)])
    cfg = config.model_copy(update={"calibration": cal})
    reg = fake_registry(cfg, {LITE: ["Paris."]})
    conf, _ = await ConfidenceChecker(cfg, reg).check(
        "Q?", "Paris", [_gen_step(medium)], MEDIUM_PROFILE, cfg.apps["ar_assistant"]
    )
    assert conf.details["raw_score"] == 1.0
    assert conf.score == 0.6
    assert conf.passed is False  # 0.6 real accuracy < 0.7 pass mark
    assert conf.details["calibration"] == "train-test"


# --- fitting command ------------------------------------------------------------


def _run(rows, calibration=None):
    return {"name": "train-x", "calibration": calibration, "results": rows}


def _row(item, conf, ok, system="neuroroute", error=None):
    return {"item_id": item, "system": system, "confidence": conf, "correct": ok,
            "error": error}  # fmt: skip


def test_train_pairs_use_only_train_neuroroute_scored_rows():
    from neuroroute.calibrate import train_pairs
    from neuroroute.evalset import split_for

    ids = [f"own-{n:03d}" for n in range(60)]
    train = [i for i in ids if split_for(i) == "train"]
    test = [i for i in ids if split_for(i) == "test"]
    rows = [
        _row(train[0], 0.9, True),
        _row(test[0], 0.9, True),  # test split: never used to fit
        _row(train[1], 0.9, True, system="fixed_a"),
        _row(train[2], None, True),
        _row(train[3], 0.9, None),  # unscored
        _row(train[4], 0.9, False, error="boom"),
    ]
    assert train_pairs(_run(rows)) == [(0.9, True)]
    with pytest.raises(ValueError):
        train_pairs(_run(rows, calibration="train0"))


def test_calibrate_cli_prints_config_block(tmp_path, capsys):
    from neuroroute.calibrate import main
    from neuroroute.evalset import split_for

    train = [i for i in (f"own-{n:03d}" for n in range(200)) if split_for(i) == "train"][:40]
    rows = [_row(i, 0.9, k % 2 == 0) for k, i in enumerate(train)]
    p = tmp_path / "train.json"
    p.write_text(__import__("json").dumps(_run(rows)), encoding="utf-8")
    assert main([str(p)]) == 0
    out = capsys.readouterr().out
    assert "fitted_on: train-x" in out and "points: [[0.9, 0.5]]" in out
    assert "ECE raw 0.4 -> calibrated 0.0" in out


def test_calibrate_cli_too_few_points(tmp_path, capsys):
    from neuroroute.calibrate import main

    p = tmp_path / "t.json"
    p.write_text('{"results": []}', encoding="utf-8")
    assert main([str(p)]) == 2
    assert "at least" in capsys.readouterr().err
