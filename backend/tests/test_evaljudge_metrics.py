"""T-06.03: rubric judge (fake models) and metrics maths (hand-computed)."""

import pytest

from neuroroute.evaljudge import RubricJudge, Verdict, parse_verdict
from neuroroute.evalmetrics import by_system, by_task, group_metrics, percentile, report, savings
from neuroroute.evalrun import (
    Answer,
    DiskCache,
    ItemResult,
    JudgeError,
    Retryable,
    Runner,
)
from neuroroute.evalset import LICENCES, EvalItem, split_for
from neuroroute.providers.base import ProviderError, RateLimited
from neuroroute.providers.registry import fake_registry


def mk(id="own-001", gold="cool under running water for 20 minutes", answer_type="open"):
    return EvalItem(
        id=id, app_id="ar_assistant", input={"text": "I burned my hand"}, gold=gold,
        answer_type=answer_type, task="qa", risk="high", split=split_for(id),
        source="own", licence=LICENCES["own"], source_ref="t",
    )  # fmt: skip


def row(system="s", item="i", correct=True, cost=0.0, ms=0.0, esc=0, error=None):
    return ItemResult(
        item_id=item, system=system, correct=correct, cost_usd_est=cost, ms=ms,
        escalations=esc, error=error,
    )  # fmt: skip


# --- verdict parsing ---------------------------------------------------------


@pytest.mark.parametrize(
    "text,score",
    [
        ('{"score": 1, "reason": "all points"}', 1),
        ('Here you go:\n```json\n{"score": 0, "reason": "misses time"}\n```', 0),
        ('{"score": 1} trailing {"x": 2}', 1),
    ],
)
def test_parse_verdict_ok(text, score):
    assert parse_verdict(text)[0] == score


@pytest.mark.parametrize(
    "text",
    ["no json here", '{"score": 2}', '{"score": "1"}', '{"score": true}', '{"reason": "x"}',
     "{broken", "[1]"],
)  # fmt: skip
def test_parse_verdict_bad(text):
    with pytest.raises(JudgeError):
        parse_verdict(text)


# --- judge -------------------------------------------------------------------


def test_judge_is_from_another_family(config, registry, tmp_path):
    j = RubricJudge(config, registry, DiskCache(tmp_path))
    for m in config.models:
        if m.skill == "general" and not m.fallback_only:
            jm = j.judge_model(m.id)
            assert config.model(jm).family != m.family


def test_judge_for_unknown_answer_model_avoids_large_family(config, registry, tmp_path):
    j = RubricJudge(config, registry, DiskCache(tmp_path))
    large_family = config.model(config.tiers["large"]).family
    assert config.model(j.judge_model(None)).family != large_family
    assert config.model(j.judge_model("nope/model")).family != large_family


async def test_judge_grades_and_caches(config, tmp_path):
    answer_model = config.tiers["large"]
    jm = RubricJudge(config, fake_registry(config), DiskCache(tmp_path)).judge_model(answer_model)
    reg = fake_registry(config, {jm: ['{"score": 1, "reason": "covers it"}']}, default=None)
    judge = RubricJudge(config, reg, DiskCache(tmp_path))
    v = await judge.grade(mk(), "Cool it under running water for 20 minutes.", answer_model)
    assert v.score == 1 and v.judge_model == jm and v.cost_usd_est > 0 and not v.cached
    v2 = await judge.grade(mk(), "Cool it under running water for 20 minutes.", answer_model)
    assert v2.cached and v2.score == 1
    assert len(reg.model(jm).calls) == 1  # second grade came from disk
    sent = str(reg.model(jm).calls[0])
    assert "20 minutes" in sent and "Reference key points" in sent


async def test_judge_cache_key_depends_on_answer_and_gold(config, registry, tmp_path):
    j = RubricJudge(config, registry, DiskCache(tmp_path))
    k = j.key(mk(), "a", "m")
    assert k != j.key(mk(), "b", "m")
    assert k != j.key(mk(gold="other"), "a", "m")
    assert k != j.key(mk(), "a", "m2")


async def test_empty_answer_scores_zero_without_a_call(config, tmp_path):
    reg = fake_registry(config, default=None)
    v = await RubricJudge(config, reg, DiskCache(tmp_path)).grade(mk(), "  ", None)
    assert v.score == 0
    assert not any(reg.model(m.id).calls for m in config.models)


async def test_judge_rate_limit_on_every_judge_is_retryable(config, tmp_path):
    j = RubricJudge(config, fake_registry(config), DiskCache(tmp_path))
    limited = {m: [RateLimited("429")] for m in j.judge_models(None)}
    reg = fake_registry(config, limited, default=None)
    with pytest.raises(Retryable):
        await RubricJudge(config, reg, DiskCache(tmp_path)).grade(mk(), "x", None)


def test_backup_judges_are_other_family_strongest_first(config, registry, tmp_path):
    j = RubricJudge(config, registry, DiskCache(tmp_path))
    for answer in (config.tiers["small"], config.tiers["large"]):
        ms = j.judge_models(answer)
        assert ms[0] == j.judge_model(answer) and len(ms) >= 2 and len(set(ms)) == len(ms)
        fam = config.model(answer).family
        assert all(config.model(m).family != fam and config.model(m).skill == "general" for m in ms)
        assert not any(m.endswith(":free") for m in ms)


async def test_rate_limited_judge_falls_back_to_next_judge(config, tmp_path):
    """test2: 45 open answers stayed unscored when the one judge hit its daily limit."""
    j = RubricJudge(config, fake_registry(config), DiskCache(tmp_path))
    first, second = j.judge_models(None)[:2]
    reg = fake_registry(
        config,
        {first: [RateLimited("429")], second: ['{"score": 1, "reason": "ok"}']},
        default=None,
    )
    judge = RubricJudge(config, reg, DiskCache(tmp_path))
    v = await judge.grade(mk(), "x", None)
    assert v.score == 1 and v.judge_model == second
    v2 = await judge.grade(mk(), "x", None)  # cached under the backup: no new calls
    assert v2.cached and len(reg.model(first).calls) == 1


async def test_mix_of_rate_limits_and_errors_is_retryable(config, tmp_path):
    """A 429 may clear later, so the item is retried, not left unscored."""
    j = RubricJudge(config, fake_registry(config), DiskCache(tmp_path))
    first, *rest = j.judge_models(None)
    replies = {first: [ProviderError("boom")], **{m: [RateLimited("429")] for m in rest}}
    reg = fake_registry(config, replies, default=None)
    with pytest.raises(Retryable) as e:
        await RubricJudge(config, reg, DiskCache(tmp_path)).grade(mk(), "x", None)
    assert first in str(e.value)  # every failure names its judge


def test_unknown_answer_model_gets_same_judges_as_none(config, registry, tmp_path):
    j = RubricJudge(config, registry, DiskCache(tmp_path))
    assert j.judge_models("nope/model") == j.judge_models(None)


def test_no_backup_judges_leaves_only_the_main_judge(config, registry, tmp_path):
    main = RubricJudge(config, registry, DiskCache(tmp_path)).judge_model(None)
    fam = config.model(config.tiers["large"]).family
    cfg = config.model_copy(
        update={"models": [m for m in config.models if m.family == fam or m.id == main]}
    )
    assert RubricJudge(cfg, registry, DiskCache(tmp_path)).judge_models(None) == [main]


@pytest.mark.parametrize("reply", [ProviderError("boom"), "not json"])
async def test_judge_failure_raises_and_is_not_cached(config, tmp_path, reply):
    jm = RubricJudge(config, fake_registry(config), DiskCache(tmp_path)).judge_model(None)
    reg = fake_registry(config, {jm: [reply]}, default=None)
    with pytest.raises(JudgeError):
        await RubricJudge(config, reg, DiskCache(tmp_path)).grade(mk(), "x", None)
    assert not list(tmp_path.rglob("*.json"))


# --- judge inside the runner -------------------------------------------------


class Sys:
    name = "s"

    def models(self):
        return ["m"]

    async def answer(self, req):
        return Answer(answer="cool it", details={"model": "m"})


class FakeJudge:
    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    async def grade(self, item, answer, answer_model):
        self.calls += 1
        x = self.script.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


async def _nosleep(_):
    pass


async def test_runner_judges_open_items_only(tmp_path):
    judge = FakeJudge([Verdict(score=1, judge_model="j", cost_usd_est=0.5)])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    res = await r.run([mk("own-001"), mk("own-002", gold="18", answer_type="number")])
    assert judge.calls == 1
    assert res[0].correct is True and res[0].details["judge"]["judge_model"] == "j"
    assert res[0].cost_usd_est == 0  # judge cost is not the system's cost
    assert res[1].correct is False  # exact match, no judge


async def test_runner_retries_judge_429(tmp_path):
    judge = FakeJudge([Retryable("429"), Verdict(score=0)])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    res = await r.run([mk()])
    assert judge.calls == 2 and res[0].correct is False


async def test_runner_judge_error_twice_leaves_item_unscored(tmp_path):
    judge = FakeJudge([JudgeError("bad json"), JudgeError("bad json")])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    res = await r.run([mk()])
    assert judge.calls == 2  # one retry (D71), then give up
    assert res[0].correct is None and "bad json" in res[0].details["judge_error"]


async def test_runner_retries_judge_error_once(tmp_path):
    """D71: own-ar-008 / own-ar-026 stayed unscored after one failed judge call."""
    judge = FakeJudge([JudgeError("judge call failed: timeout"), Verdict(score=1)])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    res = await r.run([mk()])
    assert judge.calls == 2 and res[0].correct is True and "judge_error" not in res[0].details


async def test_runner_judges_sentence_gold_short_items(tmp_path):
    """D71: a `short` item whose gold is a full sentence goes to the judge."""
    judge = FakeJudge([Verdict(score=1)])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    gold = "Tuesday and Thursday, 7 pm to 8:30 pm IST."
    res = await r.run([mk("own-sup-004", gold=gold, answer_type="short")])
    assert judge.calls == 1 and res[0].correct is True


async def test_runner_scores_one_word_short_items_without_judge(tmp_path):
    judge = FakeJudge([])
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=judge, sleep=_nosleep)
    res = await r.run([mk("own-003", gold="cool it", answer_type="short")])
    assert judge.calls == 0 and res[0].correct is True


async def test_runner_without_judge_leaves_open_unscored(tmp_path):
    res = await Runner([Sys()], DiskCache(tmp_path), root=tmp_path, sleep=_nosleep).run([mk()])
    assert res[0].correct is None


# --- metrics (hand-computed) -------------------------------------------------


def test_percentile_hand_computed():
    xs = [100, 200, 300, 400]
    assert percentile(xs, 50) == 250  # rank 1.5 -> halfway 200..300
    assert percentile(xs, 95) == pytest.approx(385)  # rank 2.85 -> 300 + 0.85*100
    assert percentile([7], 95) == 7
    assert percentile([], 50) is None
    assert percentile([3, 1, 2], 0) == 1 and percentile([3, 1, 2], 100) == 3
    with pytest.raises(ValueError):
        percentile(xs, 101)


def test_group_metrics_hand_computed():
    rows = [
        row(correct=True, cost=0.01, ms=100, esc=0),
        row(correct=False, cost=0.03, ms=300, esc=1),
        row(correct=None, cost=0.02, ms=200, esc=2),  # open, unscored
        row(correct=False, cost=0.0, ms=5000, error="boom"),  # error: wrong, no latency
    ]
    m = group_metrics(rows)
    assert m["items"] == 4 and m["scored"] == 3 and m["unscored"] == 1
    assert m["correct"] == 1 and m["accuracy"] == round(1 / 3, 4)
    assert m["cost_usd_est"] == 0.06 and m["cost_per_item"] == 0.015
    assert m["p50_ms"] == 200 and m["p95_ms"] == 290  # 200 + 0.9*100 (error row excluded)
    assert m["escalation_rate"] == 0.5 and m["errors"] == 1


def test_group_metrics_empty_and_all_unscored():
    assert group_metrics([])["accuracy"] is None
    assert group_metrics([])["escalation_rate"] is None
    m = group_metrics([row(correct=None)])
    assert m["accuracy"] is None and m["unscored"] == 1


def test_by_system_and_savings_hand_computed():
    rows = [
        row("neuroroute", "a", True, 0.01), row("neuroroute", "b", True, 0.01),
        row("fixed_a", "a", True, 0.04), row("fixed_a", "b", False, 0.04),
    ]  # fmt: skip
    m = by_system(rows)
    assert m["neuroroute"]["accuracy"] == 1.0 and m["fixed_a"]["accuracy"] == 0.5
    s = savings(m, "neuroroute", "fixed_a")
    assert s == {"vs": "fixed_a", "saving_pct": 75.0, "accuracy_delta": 0.5}


def test_savings_edge_cases():
    m = by_system([row("neuroroute", cost=0.01), row("free", cost=0.0)])
    assert savings(m, "neuroroute", "free")["saving_pct"] is None  # baseline cost 0
    assert savings(m, "neuroroute", "missing") is None
    m2 = by_system([row("neuroroute", correct=None), row("b", correct=True, cost=1)])
    assert savings(m2, "neuroroute", "b")["accuracy_delta"] is None


def test_by_task_breakdown():
    rows = [
        row("neuroroute", "c1", True, 0.01), row("fixed_a", "c1", True, 0.05),
        row("neuroroute", "q1", False, 0.02), row("fixed_a", "q1", True, 0.02),
        row("neuroroute", "zz", True),
    ]  # fmt: skip
    t = by_task(rows, {"c1": "calc", "q1": "qa"})
    assert set(t) == {"calc", "qa", "unknown"}
    assert t["calc"]["neuroroute"]["accuracy"] == 1.0
    rep = report(rows, {"c1": "calc", "q1": "qa"})
    assert rep["task_savings"]["calc"]["fixed_a"]["saving_pct"] == 80.0
    assert rep["task_savings"]["qa"]["fixed_a"]["accuracy_delta"] == -1.0
    assert rep["task_savings"]["unknown"] == {}  # no baseline for that task
    assert set(rep["savings"]) == {"fixed_a"}


async def test_runner_judge_retries_exhausted_leaves_item_unscored(tmp_path):
    """test2 crash: 429s + one judge error used up the loop with no verdict."""
    r = Runner([Sys()], DiskCache(tmp_path), root=tmp_path, judge=None, sleep=_nosleep)
    n = r.max_retries
    judge = FakeJudge([Retryable("429")] * n + [JudgeError("bad json"), Retryable("429")])
    r.judge = judge
    res = await r.run([mk()])
    assert judge.calls == n + 2
    assert res[0].correct is None and "exhausted" in res[0].details["judge_error"]


@pytest.mark.parametrize("bad", [ProviderError("empty answer: token cap"), '{"score": 1, "r'])
async def test_failed_judge_falls_back_to_next_judge(config, tmp_path, bad):
    """test2: a cut-off JSON verdict or an empty thinking reply left items unscored."""
    j = RubricJudge(config, fake_registry(config), DiskCache(tmp_path))
    first, second = j.judge_models(None)[:2]
    script = {first: [bad], second: ['{"score": 0, "reason": "misses it"}']}
    reg = fake_registry(config, script, default=None)
    v = await RubricJudge(config, reg, DiskCache(tmp_path)).grade(mk(), "x", None)
    assert v.score == 0 and v.judge_model == second
