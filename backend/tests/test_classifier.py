"""Fine-tuned classifier as an estimator layer (T-07.03). Fake classifier only."""

import logging

import pytest

from neuroroute.pipeline import classifier as clf
from neuroroute.pipeline.estimator import Estimator, rules_profile
from neuroroute.pipeline.judge import JudgeLayer
from neuroroute.pipeline.types import NormalizedRequest
from neuroroute.providers.registry import fake_registry

HEADS = {
    "difficulty": ["easy", "medium", "hard"],
    "risk": ["low", "high"],
    "needs_retrieval": [False, True],
    "needs_tool": ["none", "calculator", "web_search", "clock"],
    "task": ["qa", "calc", "summarize", "code", "vision_qa", "doc_qa", "chat"],
}


def probs(**picks):
    """Probabilities per head: the picked class gets p (default 0.97), rest share 1-p."""
    out = {}
    for head, classes in HEADS.items():
        value, p = picks.get(head, (classes[0], 0.97))
        rest = (1 - p) / (len(classes) - 1)
        out[head] = [p if c == value else rest for c in classes]
    return out


class FakeClassifier:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or probs(), error, []

    def predict(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.result


def req(text="Explain why the sky is blue in a few short sentences please", **kw):
    return NormalizedRequest(app_id="support_bot", text=text, length=len(text), lang="en", **kw)


async def refine(config, fake, r=None):
    r = r or req()
    layer = clf.ClassifierLayer(config, fake)
    return await layer.refine(r, rules_profile(r, config))


# --- score maths ------------------------------------------------------------------


@pytest.mark.parametrize(
    "p,score",
    [([1, 0, 0], 0.0), ([0, 1, 0], 0.5), ([0, 0, 1], 1.0), ([0.5, 0.3, 0.2], 0.35)],
)
def test_complexity_score_is_expected_difficulty(p, score):
    assert clf.complexity_score(p) == pytest.approx(score)


def test_confidence_is_top_difficulty_probability():
    assert clf.confidence([0.2, 0.7, 0.1]) == pytest.approx(0.7)


# --- layer behaviour ----------------------------------------------------------------


async def test_classifier_sets_score_difficulty_and_confidence(config):
    p, steps = await refine(config, FakeClassifier(probs(difficulty=("hard", 0.9))))
    assert p.difficulty == "hard"
    assert p.complexity_score == pytest.approx(0.9 + 0.05 * 0.5, abs=0.01)
    assert p.estimator_confidence == pytest.approx(0.9)
    assert any("classifier" in r for r in p.reasons)
    assert steps == []  # local model: no provider call, no cost


async def test_classifier_fills_task_tool_retrieval_when_rules_are_weak(config):
    fake = FakeClassifier(
        probs(task=("calc", 0.9), needs_tool=("calculator", 0.9), needs_retrieval=(True, 0.9))
    )
    p, _ = await refine(config, fake)
    assert (p.task, p.needs_tool, p.needs_retrieval) == ("calc", "calculator", True)


async def test_rules_hard_signals_win(config):
    """image -> vision task; 'what time is it' -> clock; rules' high risk stays high."""
    fake = FakeClassifier(probs())  # says qa / none / low risk
    r = req("what time is it now? my medicine dose is due", input_types=["text", "image"])
    rules = rules_profile(r, config)
    assert (rules.task, rules.needs_tool, rules.risk) == ("vision_qa", "clock", "high")
    p, _ = await clf.ClassifierLayer(config, fake).refine(r, rules)
    assert (p.task, p.needs_tool, p.risk) == ("vision_qa", "clock", "high")
    assert p.needs_vision and p.needs_verification


async def test_classifier_can_raise_risk_but_never_lower_it(config):
    p, _ = await refine(config, FakeClassifier(probs(risk=("high", 0.9))))
    assert p.risk == "high" and p.needs_verification


async def test_empty_text_skips_the_classifier(config):
    fake = FakeClassifier()
    r = req("", input_types=["image"])
    p, _ = await clf.ClassifierLayer(config, fake).refine(r, rules_profile(r, config))
    assert fake.calls == []
    assert p == rules_profile(r, config)


async def test_classifier_error_keeps_rules_profile(config):
    p, _ = await refine(config, FakeClassifier(error=RuntimeError("boom")))
    rules = rules_profile(req(), config)
    assert p.complexity_score == rules.complexity_score
    assert any("classifier failed" in r for r in p.reasons)


# --- with the judge -----------------------------------------------------------------


def estimator(config, fake):
    judge = JudgeLayer(config, fake_registry(config))
    return Estimator(config, layers=[clf.ClassifierLayer(config, fake), judge])


async def test_high_confidence_means_no_judge_call(config):
    profile, steps = await estimator(config, FakeClassifier(probs())).estimate(req())
    assert [s.type for s in steps] == []
    assert profile.estimator_confidence >= config.estimator.unsure_below


async def test_low_confidence_calls_the_judge(config):
    fake = FakeClassifier(probs(difficulty=("medium", 0.4)))
    _, steps = await estimator(config, fake).estimate(req())
    assert [s.type for s in steps] == ["judge"]


# --- building it: flag + missing model fallback --------------------------------------


def test_flag_off_means_no_classifier_layer(config):
    off = config.model_copy(
        update={"estimator": config.estimator.model_copy(update={"classifier": None})}
    )
    assert clf.build_layer(off) is None


def test_missing_model_warns_and_falls_back(config, tmp_path, caplog):
    cfg = config.model_copy(
        update={
            "estimator": config.estimator.model_copy(
                update={"classifier": clf.ClassifierConfig(model_dir=str(tmp_path / "nope"))}
            )
        }
    )
    with caplog.at_level(logging.WARNING):
        assert clf.build_layer(cfg) is None
    assert "classifier" in caplog.text and "rules + judge" in caplog.text


async def test_pipeline_works_without_a_model(config):
    """Default config points at a model dir that tests don't have: still runs."""
    from neuroroute.pipeline.pipeline import Pipeline

    pipe = Pipeline(config, fake_registry(config), None)
    profile, _ = await pipe.estimator.estimate(req())
    assert profile.task


# --- comparison report (rules-only vs + classifier) ---------------------------------


def _items():
    from neuroroute.evalset import load_eval_set

    return [i for i in load_eval_set() if i.split == "test" and i.input.text][:12]


async def test_compare_reports_judge_rate_accuracy_cost_and_latency(config):
    from neuroroute.estimator_compare import compare

    sure = FakeClassifier(probs())  # always confident -> judge never needed
    rep = await compare(_items(), config, clf.ClassifierLayer(config, sure))
    rules, both = rep["rules_only"], rep["with_classifier"]
    assert rep["items"] == 12
    for side in (rules, both):
        assert {"judge_call_rate", "accuracy", "tier_mix", "est_cost_usd", "ms_p50"} <= set(side)
        assert set(side["accuracy"]) == {"task", "risk", "needs_tool", "needs_retrieval"}
    assert both["judge_call_rate"] == 0.0
    assert both["judge_call_rate"] <= rules["judge_call_rate"]


async def test_compare_unsure_classifier_keeps_judge_calls(config):
    from neuroroute.estimator_compare import compare

    unsure = FakeClassifier(probs(difficulty=("medium", 0.4)))
    rep = await compare(_items(), config, clf.ClassifierLayer(config, unsure))
    assert rep["with_classifier"]["judge_call_rate"] == 1.0


# --- review fixes: bad model files, failures hand over to the judge ---------------


def test_heads_must_match_taskprofile_vocab():
    good = clf._default_heads()
    clf.validate_heads(good, {})
    for bad in (
        {k: v for k, v in good.items() if k != "task"},  # head missing
        {**good, "needs_tool": ["none", "calc"]},  # old / wrong class names
        {**good, "needs_retrieval": ["false", "true"]},  # strings, not bools
        {**good, "risk": ["high", "low"]},  # wrong order
    ):
        with pytest.raises(ValueError):
            clf.validate_heads(bad, {})
    with pytest.raises(ValueError):
        clf.validate_heads(good, {"difficulty": 0})  # temperature must be > 0


def test_bad_heads_json_warns_at_startup_and_falls_back(config, tmp_path, caplog):
    import json

    for f in clf.FILES:
        (tmp_path / f).write_text("{}", encoding="utf-8")
    (tmp_path / "heads.json").write_text(json.dumps({"heads": {"difficulty": ["easy"]}}))
    cfg = config.model_copy(
        update={
            "estimator": config.estimator.model_copy(
                update={"classifier": clf.ClassifierConfig(model_dir=str(tmp_path))}
            )
        }
    )
    with caplog.at_level(logging.WARNING):
        assert clf.build_layer(cfg) is None
    assert "rules + judge" in caplog.text


async def test_classifier_error_hands_over_to_the_judge(config):
    """Rules confidence is over-confident (D76): a broken classifier must not
    silently skip the judge."""
    _, steps = await estimator(config, FakeClassifier(error=RuntimeError("boom"))).estimate(req())
    assert [s.type for s in steps] == ["judge"]


async def test_wrong_shaped_output_counts_as_a_classifier_error(config):
    bad = probs()
    bad["task"] = [1.0]  # model and heads.json disagree
    p, _ = await refine(config, FakeClassifier(bad))
    assert any("classifier failed" in r for r in p.reasons)
    assert p.estimator_confidence == 0.0


async def test_compare_scores_difficulty_on_labelled_test_items(config):
    from neuroroute.estimator_compare import compare

    items = _items()
    gold = {items[0].id: "easy", items[1].id: "hard"}  # only 2 have a label
    sure_easy = FakeClassifier(probs())  # always easy
    rep = await compare(items, config, clf.ClassifierLayer(config, sure_easy), difficulty=gold)
    both = rep["with_classifier"]
    assert both["difficulty"] == {"n": 2, "accuracy": 0.5, "macro_f1": 0.333}
    assert set(rep["rules_only"]["difficulty"]) == {"n", "accuracy", "macro_f1"}


async def test_compare_without_difficulty_labels_says_so(config):
    from neuroroute.estimator_compare import compare

    rep = await compare(_items(), config, clf.ClassifierLayer(config, FakeClassifier()))
    assert rep["with_classifier"]["difficulty"] == {"n": 0}
