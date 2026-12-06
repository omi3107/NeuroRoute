"""T-06.04: eval report (charts + JSON + markdown) from fixture results."""

import json

import pytest

from neuroroute.evalreport import build, calibration, main, write_report
from neuroroute.evalrun import ItemResult, export
from neuroroute.evalset import split_for

# ids whose deterministic split is "test" / "train"
TEST_IDS = [i for i in (f"own-{n:03d}" for n in range(200)) if split_for(i) == "test"]
TRAIN_IDS = [i for i in (f"own-{n:03d}" for n in range(200)) if split_for(i) == "train"]


def r(item, system="neuroroute", correct=True, conf=None, cost=0.01, ms=100.0, error=None):
    return ItemResult(
        item_id=item, system=system, correct=correct, confidence=conf, cost_usd_est=cost,
        ms=ms, error=error,
    )  # fmt: skip


# --- calibration -------------------------------------------------------------


def test_calibration_buckets_hand_computed():
    rows = [
        r(TEST_IDS[0], conf=0.95, correct=True),
        r(TEST_IDS[1], conf=0.91, correct=False),
        r(TEST_IDS[2], conf=0.15, correct=False),
        r(TEST_IDS[3], conf=1.0, correct=True),  # 1.0 goes in the top bucket
        r(TEST_IDS[4], conf=0.0, correct=False),
    ]
    c = calibration(rows)
    assert len(c["buckets"]) == 10 and c["n"] == 5
    top = c["buckets"][9]
    assert top["n"] == 3 and top["accuracy"] == round(2 / 3, 4)
    assert top["mean_confidence"] == round((0.95 + 0.91 + 1.0) / 3, 4)
    assert c["buckets"][1]["n"] == 1 and c["buckets"][1]["accuracy"] == 0.0
    assert c["buckets"][0]["n"] == 1
    assert c["buckets"][5]["n"] == 0 and c["buckets"][5]["accuracy"] is None
    # ECE = sum n_b/N * |acc_b - conf_b|
    ece = 3 / 5 * abs(2 / 3 - (0.95 + 0.91 + 1.0) / 3) + 1 / 5 * 0.15 + 1 / 5 * 0.0
    assert c["ece"] == pytest.approx(ece, abs=1e-4)


def test_calibration_uses_test_split_scored_rows_of_one_system_only():
    rows = [
        r(TEST_IDS[0], conf=0.9),
        r(TRAIN_IDS[0], conf=0.9),  # train: left out
        r(TEST_IDS[1], conf=None),  # no confidence
        r(TEST_IDS[2], conf=0.9, correct=None),  # unscored open item
        r(TEST_IDS[3], system="fixed_a", conf=0.9),  # other system
        r(TEST_IDS[4], conf=0.9, error="boom", correct=False),  # errors are left out
    ]
    assert calibration(rows)["n"] == 1


def test_calibration_wording_not_calibrated_until_validated():
    few = calibration([r(TEST_IDS[0], conf=0.9)])
    assert few["status"] == "not validated"
    assert "not calibrated until validated" in few["note"].lower()
    empty = calibration([])
    assert empty["n"] == 0 and empty["ece"] is None and empty["status"] == "not validated"
    # enough items and a large gap -> checked, but not calibrated
    bad = calibration([r(i, conf=0.95, correct=False) for i in TEST_IDS[:30]])
    assert bad["status"] == "not calibrated" and bad["ece"] > 0.1
    good = calibration([r(i, conf=0.95, correct=k != 0) for k, i in enumerate(TEST_IDS[:30])])
    assert good["status"] == "calibrated on test split"


def test_calibration_rejects_bad_confidence():
    with pytest.raises(ValueError):
        calibration([r(TEST_IDS[0], conf=1.5)])


# --- build / write -----------------------------------------------------------


def _run(tmp_path):
    rows = []
    for k, i in enumerate(TEST_IDS[:4]):
        rows.append(r(i, "neuroroute", correct=k != 3, conf=0.8, cost=0.002, ms=900))
        rows.append(r(i, "fixed_a", correct=True, cost=0.01, ms=1500))
        rows.append(r(i, "fixed_b", correct=k < 2, cost=0.001, ms=700))
    task_of = {i: "qa" for i in TEST_IDS[:4]}
    return export(rows, {"name": "fx", "split": "test"}, tmp_path, "fx", task_of)


def test_build_has_chart_data_and_table(tmp_path):
    data = build(json.loads(_run(tmp_path).read_text(encoding="utf-8")))
    pts = {p["system"]: p for p in data["cost_vs_accuracy"]}
    assert set(pts) == {"neuroroute", "fixed_a", "fixed_b"}
    assert pts["fixed_a"]["accuracy"] == 1.0 and pts["fixed_a"]["cost_per_item"] == 0.01
    assert data["calibration"]["n"] == 4
    assert [row["system"] for row in data["table"]][0] == "neuroroute"
    assert data["savings"]["fixed_a"]["saving_pct"] == 80.0


def test_write_report_files(tmp_path):
    out = write_report(_run(tmp_path), tmp_path / "rep")
    for f in ("report.json", "report.md", "cost_vs_accuracy.png", "calibration.png"):
        assert (out / f).exists() and (out / f).stat().st_size > 0, f
    assert (out / "cost_vs_accuracy.png").read_bytes()[:4] == b"\x89PNG"
    md = (out / "report.md").read_text(encoding="utf-8")
    assert "| neuroroute |" in md and "not calibrated until validated" in md.lower()
    assert "80.0%" in md  # saving vs fixed_a
    js = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert js["cost_vs_accuracy"] and js["calibration"]["buckets"]


def test_report_from_run_with_no_scored_items(tmp_path):
    p = export([r(TEST_IDS[0], correct=None)], {"name": "x"}, tmp_path, "x")
    out = write_report(p, tmp_path / "rep")
    assert "n/a" in (out / "report.md").read_text(encoding="utf-8")


def test_cli_missing_file_is_clean_error(tmp_path, capsys):
    assert main([str(tmp_path / "nope.json")]) == 2
    assert "not found" in capsys.readouterr().err


def test_cli_writes_next_to_run(tmp_path):
    p = _run(tmp_path)
    assert main([str(p)]) == 0
    assert (tmp_path / "fx-report" / "report.md").exists()


def test_fair_cost_reprices_fallback_answers_at_the_tier_model(config):
    """D84: Fixed A's raw cost counted pricier fallback models; fair cost re-prices."""
    from neuroroute.evalreport import fair_costs

    large = config.model(config.tiers["large"])
    other = next(m for m in config.models if m.id != large.id)

    def row(item, model, tiers):
        return ItemResult(
            item_id=item, system="fixed_a" if tiers == ["large"] else "neuroroute",
            tokens_in=1_000_000, tokens_out=0, details={"tiers": tiers, "model": model},
        )  # fmt: skip

    rows = [
        row("a", large.id, ["large"]),
        row("b", other.id, ["large"]),
        row("c", large.id, ["small", "large"]),  # routed: skipped
    ]
    out = fair_costs(rows, config.tiers, config)
    assert set(out) == {"fixed_a"}
    assert out["fixed_a"]["fallback_items"] == 1
    assert out["fixed_a"]["fair_cost_per_item"] == pytest.approx(large.price_in_per_1m)
