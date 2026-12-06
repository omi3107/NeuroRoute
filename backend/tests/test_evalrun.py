"""T-06.02: eval runner, fixed baselines, disk cache, retry, exact match (fakes only)."""

import json

import pytest

from neuroroute.evalrun import (
    Answer,
    DiskCache,
    FixedSystem,
    NeuroRouteSystem,
    Retryable,
    Runner,
    build_request,
    exact_match,
    export,
    make_systems,
    missing_kb,
    select,
    summarize,
)
from neuroroute.evalset import LICENCES, EvalItem, load_eval_set, split_for
from neuroroute.pipeline.pipeline import Pipeline
from neuroroute.providers.base import RateLimited
from neuroroute.providers.registry import fake_registry


def mk(id="own-001", gold="18", answer_type="number", **kw) -> EvalItem:
    return EvalItem(
        id=id,
        app_id=kw.pop("app_id", "support_bot"),
        input=kw.pop("input", {"text": f"question {id}"}),
        gold=gold,
        answer_type=answer_type,
        task=kw.pop("task", "qa"),
        risk="low",
        split=split_for(id),
        source="own",
        licence=LICENCES["own"],
        source_ref="test",
        **kw,
    )


class FakeSystem:
    """Scripted per call: Answer, or an exception to raise."""

    def __init__(self, name="sys", script=None, default="18"):
        self.name = name
        self.script = list(script or [])
        self.default = default
        self.calls: list[str] = []

    def models(self):
        return ["m1"]

    async def answer(self, req):
        self.calls.append(req.text)
        item = self.script.pop(0) if self.script else Answer(answer=self.default, cost_usd_est=0.01)
        if isinstance(item, Exception):
            raise item
        return item


async def no_sleep(_s):
    pass


def runner(systems, tmp_path, **kw):
    kw.setdefault("sleep", no_sleep)
    return Runner(systems, DiskCache(tmp_path / "cache"), root=tmp_path, **kw)


# --- exact match -------------------------------------------------------------


@pytest.mark.parametrize(
    "answer,gold,ok",
    [
        ("She makes $18 every day.", "18", True),
        ("Step 1: 16-3-4=9. 9*2 = 18", "18", True),
        ("The total is 57,500 dollars.", "57500", True),
        ("18.0", "18", True),
        ("It is 17.", "18", False),
        ("I don't know", "18", False),
        ("", "18", False),
        (None, "18", False),
        ("-5", "-5", True),
    ],
)
def test_exact_match_number(answer, gold, ok):
    assert exact_match(answer, gold, "number") is ok


@pytest.mark.parametrize(
    "answer,ok",
    [
        ("C", True),
        ("C. 8", True),
        ("(C)", True),
        ("The answer is C.", True),
        ("Answer: **C**", True),
        ("B", False),
        ("I think A or C", False),  # two letters: ambiguous -> wrong
        ("eight", False),
        # D71: reasons first (naming other letters), ends on the letter alone
        ("A is wrong because x. B is too small. So the best fit is:\n\nC", True),
        ("A is wrong, B too.\nAnswer: C", True),
        ("A fails and C fails.\n\n**B**\n", False),  # last line wins: B
    ],
)
def test_exact_match_choice(answer, ok):
    assert exact_match(answer, "C", "choice") is ok


def test_exact_match_short_normalises_case_and_punctuation():
    assert exact_match("The fee is RS 4,999 only.", "Rs 4,999", "short")
    assert not exact_match("The fee is Rs 5,999.", "Rs 4,999", "short")


@pytest.mark.parametrize(
    "answer,ok",
    [
        ("Total is **$460** [2, 3].\n40 x 10 = 400\n5 x 12 = 60\nFinal answer: 460", True),
        ("She earns $460.\n\nBreakdown: 40 x 10 = 400 and 5 x 12 = 60.", False),  # last number
        ("**Final Answer:** $460.00", True),
        ("Final answer: 461\nwait, 460", False),  # the marked line wins
        ("final answer - 1,460", False),
    ],
)
def test_exact_match_number_prefers_final_answer_line(answer, ok):
    assert exact_match(answer, "460", "number") is ok


def test_number_items_ask_for_a_final_answer_line_for_every_system():
    req = build_request(mk(gold="18", answer_type="number"))
    assert req.text.startswith("question own-001") and req.text.endswith("Final answer: <number>")
    assert "Final answer" not in build_request(mk(gold="x", answer_type="short")).text


@pytest.mark.parametrize(
    "gold",
    [
        "Tuesday and Thursday, 7 pm to 8:30 pm IST.",
        "Hold the power button on the right arm for three seconds and choose Power off.",
        "Two letters that make one sound, like sh in ship.",
    ],
)
def test_exact_match_sentence_gold_goes_to_judge(gold):
    """D71: a full-sentence gold can't appear word for word; unscored -> judge."""
    assert exact_match("Classes run Tue and Thu evenings, 7-8:30 pm.", gold, "short") is None


@pytest.mark.parametrize("gold", ["Rs 4,999", "chip, lunch and chin", "wrong email or password"])
def test_exact_match_short_phrase_gold_still_exact(gold):
    assert exact_match(f"It is {gold}.", gold, "short") is True
    assert exact_match("Something else.", gold, "short") is False


def test_exact_match_open_is_unscored():
    assert exact_match("anything", "key points", "open") is None


# --- runner: cache, resume, retry --------------------------------------------


async def test_results_stored_per_system_and_item(tmp_path):
    a, b = FakeSystem("a"), FakeSystem("b", default="17")
    items = [mk("own-001"), mk("own-002")]
    res = await runner([a, b], tmp_path).run(items)
    assert {(r.system, r.item_id) for r in res} == {
        ("a", "own-001"), ("a", "own-002"), ("b", "own-001"), ("b", "own-002"),
    }  # fmt: skip
    assert summarize(res)["a"]["accuracy"] == 1.0
    assert summarize(res)["b"]["accuracy"] == 0.0


async def test_restart_skips_cached_items(tmp_path):
    items = [mk(f"own-{i:03d}") for i in range(4)]
    first = FakeSystem()
    await runner([first], tmp_path).run(items[:2])  # "killed" after two items
    second = FakeSystem()
    res = await runner([second], tmp_path).run(items)
    assert len(second.calls) == 2  # only the two new items were called
    assert [r.cached for r in res] == [True, True, False, False]
    assert all(r.correct for r in res)


async def test_cache_key_changes_with_prompt_and_models(tmp_path):
    cache = DiskCache(tmp_path)
    s = FakeSystem()
    k1 = cache.key(s, mk(input={"text": "a"}))
    assert k1 != cache.key(s, mk(input={"text": "b"}))
    s.models = lambda: ["m2"]
    assert k1 != cache.key(s, mk(input={"text": "a"}))


async def test_corrupt_cache_file_is_a_miss(tmp_path):
    s = FakeSystem()
    item = mk()
    cache = DiskCache(tmp_path / "cache")
    p = cache.root / f"{cache.key(s, item)}.json"
    p.parent.mkdir(parents=True)
    p.write_text("{half", encoding="utf-8")
    res = await runner([s], tmp_path).run([item])
    assert len(s.calls) == 1 and res[0].correct


async def test_retry_on_rate_limit_then_success(tmp_path):
    slept = []

    async def sleep(s):
        slept.append(s)

    s = FakeSystem(script=[Retryable("429"), Retryable("429"), Answer(answer="18")])
    res = await runner([s], tmp_path, sleep=sleep, base_delay_s=1).run([mk()])
    assert res[0].correct and res[0].error is None
    assert slept == [1, 2]  # exponential back-off


async def test_backoff_is_capped(tmp_path):
    slept = []

    async def sleep(s):
        slept.append(s)

    s = FakeSystem(script=[Retryable("429")] * 4 + [Answer(answer="18")])
    await runner([s], tmp_path, sleep=sleep, base_delay_s=10, max_delay_s=25).run([mk()])
    assert slept == [10, 20, 25, 25]


async def test_gives_up_after_max_retries_and_does_not_cache(tmp_path):
    s = FakeSystem(script=[Retryable("429")] * 3)
    res = await runner([s], tmp_path, max_retries=2).run([mk()])
    assert res[0].correct is False and "rate limited" in res[0].error
    again = FakeSystem()
    res2 = await runner([again], tmp_path).run([mk()])
    assert len(again.calls) == 1 and res2[0].correct  # failure was not cached


async def test_system_error_counts_wrong_and_is_not_cached(tmp_path):
    s = FakeSystem(script=[Answer(answer=None, error="no model produced an answer")])
    res = await runner([s], tmp_path).run([mk()])
    assert res[0].correct is False and res[0].error
    assert not list((tmp_path / "cache").rglob("*.json"))


async def test_open_items_stay_unscored(tmp_path):
    res = await runner([FakeSystem()], tmp_path).run([mk(gold="points", answer_type="open")])
    assert res[0].correct is None
    assert summarize(res)["sys"]["scored"] == 0 and summarize(res)["sys"]["accuracy"] is None


async def test_missing_input_file_is_an_error_not_a_crash(tmp_path):
    (tmp_path / "doc.md").write_text("x", encoding="utf-8")
    item = mk(input={"text": "sum", "document": "doc.md"})
    (tmp_path / "doc.md").unlink()
    res = await runner([FakeSystem()], tmp_path).run([item])
    assert res[0].error.startswith("input file")


async def test_batches_and_concurrency_limit(tmp_path):
    import asyncio

    live = peak = 0

    class Slow(FakeSystem):
        async def answer(self, req):
            nonlocal live, peak
            live += 1
            peak = max(peak, live)
            await asyncio.sleep(0.01)
            live -= 1
            return Answer(answer="18")

    items = [mk(f"own-{i:03d}") for i in range(7)]
    res = await runner([Slow()], tmp_path, batch_size=3, concurrency=2).run(items)
    assert len(res) == 7 and peak <= 2


def test_bad_runner_settings_rejected(tmp_path):
    with pytest.raises(ValueError):
        runner([FakeSystem()], tmp_path, batch_size=0)


def test_empty_item_list(tmp_path):
    import asyncio

    assert asyncio.run(runner([FakeSystem()], tmp_path).run([])) == []


# --- systems through the real pipeline with fake models ---------------------


def test_unknown_system_rejected(config, registry):
    with pytest.raises(ValueError, match="unknown system"):
        make_systems(["fixed_z"], Pipeline(config, registry, None), config)


def test_fixed_plans_are_forced(config, registry):
    p = Pipeline(config, registry, None)
    a, b = make_systems(["fixed_a", "fixed_b"], p, config)
    plan = a.plan(has_doc=False, has_image=False)
    assert [(n.type, n.tier) for n in plan.nodes] == [("generate", "large")]
    assert plan.budget.max_steps == 1
    assert [(n.type, n.tier) for n in b.plan(True, False).nodes] == [
        ("doc_read", None), ("generate", "small"),
    ]  # fmt: skip


async def test_fixed_a_calls_only_the_large_model(config):
    large, small = config.tiers["large"], config.tiers["small"]
    reg = fake_registry(config, {large: ["18"]}, default=None)
    sys_ = FixedSystem("fixed_a", "large", Pipeline(config, reg, None), config)
    ans = await sys_.answer(build_request(mk()))
    assert ans.answer == "18" and ans.details["model"] == large
    assert len(reg.model(large).calls) == 1
    assert not reg.model(small).calls  # no estimator judge, no checker, no escalation
    assert ans.escalations == 0 and ans.cost_usd_est > 0


async def test_fixed_rate_limit_is_retryable(config):
    large = config.tiers["large"]
    reg = fake_registry(config, {large: [RateLimited("429 rate limited")]}, default=None)
    sys_ = FixedSystem("fixed_a", "large", Pipeline(config, reg, None), config)
    with pytest.raises(Retryable):
        await sys_.answer(build_request(mk()))


async def test_fixed_reads_documents(config, tmp_path):
    (tmp_path / "doc.md").write_text("# Fees\nThe fee is Rs 4,999.", encoding="utf-8")
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["Rs 4,999"]}, default=None)
    sys_ = FixedSystem("fixed_b", "small", Pipeline(config, reg, None), config)
    item = mk(input={"text": "What is the fee?", "document": "doc.md"})
    ans = await sys_.answer(build_request(item, tmp_path))
    assert ans.answer == "Rs 4,999"
    assert "4,999" in str(reg.model(small).calls[0])  # doc text reached the model


async def test_neuroroute_system_reports_trace(config, registry):
    sys_ = NeuroRouteSystem(Pipeline(config, registry, None), config)
    ans = await sys_.answer(build_request(mk()))
    assert ans.answer and ans.error is None
    assert ans.details["tiers"] and "stop" in ans.details
    assert ans.cost_usd_est >= 0 and ans.confidence is not None


async def test_dry_run_all_systems_on_real_set(config, registry, tmp_path):
    """Dry run: the real eval set through all three systems with fake models."""
    items = select(load_eval_set(), "test", 4)
    systems = make_systems(
        ["neuroroute", "fixed_a", "fixed_b"], Pipeline(config, registry, None), config
    )
    res = await Runner(systems, DiskCache(tmp_path), sleep=no_sleep).run(items)
    assert len(res) == 12 and not [r for r in res if r.error]
    path = export(res, {"name": "t"}, tmp_path / "out", "t")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data["summary"]) == {"neuroroute", "fixed_a", "fixed_b"}
    assert len(data["results"]) == 12
    assert (tmp_path / "out" / "t.csv").read_text(encoding="utf-8").count("\n") == 13


def test_select_split_and_limit():
    items = load_eval_set()
    test = select(items, "test", None)
    assert test and all(i.split == "test" for i in test)
    assert len(select(items, "train", 3)) == 3
    assert len(select(items, "all", None)) == len(items)


# --- D64: a real run needs the DB and the knowledge base ----------------------


def test_missing_kb_lists_apps_without_chunks(config):
    cfg = config.model_copy(
        update={"apps": {k: a.model_copy(update={"knowledge_base": True})
                         for k, a in config.apps.items()}}
    )  # fmt: skip
    assert missing_kb({"support_bot": 11}, cfg) == ["ar_assistant", "venturexr_tutor"]
    assert missing_kb({k: 3 for k in cfg.apps}, cfg) == []
    assert missing_kb({}, config) == []  # fixture apps have no KB


async def test_real_run_without_db_refuses(capsys):
    from neuroroute.evalrun import amain

    assert await amain(["--no-db", "--limit", "1"]) == 2
    assert "needs the database" in capsys.readouterr().err


async def test_neuroroute_details_break_cost_down_by_step(config, registry):
    ans = await NeuroRouteSystem(Pipeline(config, registry, None), config).answer(
        build_request(mk())
    )
    costs = ans.details["step_costs"]
    assert "generate" in costs and "check" in costs
    assert sum(v["cost_usd_est"] for v in costs.values()) == pytest.approx(ans.cost_usd_est)


def test_neuroroute_cache_key_changes_with_routing_settings(config):
    """D79: a budget, pass mark or tier change must not reuse stale answers."""
    from neuroroute.labels import with_tier_model

    def key(c):
        return DiskCache("x").key(NeuroRouteSystem(None, c), mk())  # type: ignore[arg-type]

    base = key(config)
    assert key(config) == base
    slower = config.auto_budget.model_copy(update={"overrun_cap": 3.0})
    assert key(config.model_copy(update={"auto_budget": slower})) != base
    marks = config.thresholds.model_copy(update={"low": 0.5})
    assert key(config.model_copy(update={"thresholds": marks})) != base
    swapped = with_tier_model(config, "medium", config.tiers["large"])
    assert key(swapped) != base


def test_neuroroute_cache_key_changes_with_helper_and_check_version(config, monkeypatch):
    """D84: a new helper chain or check rules must not reuse stale answers."""
    import neuroroute.evalrun as er

    def key(c):
        return DiskCache("x").key(NeuroRouteSystem(None, c), mk())  # type: ignore[arg-type]

    base = key(config)
    fb = {**config.fallbacks, "helper": list(reversed(config.fallbacks["helper"]))}
    assert key(config.model_copy(update={"fallbacks": fb})) != base
    monkeypatch.setattr(er, "CHECK_VERSION", "next")
    assert key(config) != base
