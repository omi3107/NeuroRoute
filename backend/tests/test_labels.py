"""T-07.01: difficulty labels (small-model trick) + training dataset (fakes only, D25)."""

import json
import random

import pytest

from neuroroute.evalrun import Answer, DiskCache, ItemResult, Runner
from neuroroute.evalset import LICENCES, EvalItem, split_for
from neuroroute.labels import (
    TIERS,
    LeakError,
    amain,
    build_dataset,
    difficulty_for,
    excluded_reason,
    label_run,
    make_pick,
    write_dataset,
)
from neuroroute.pipeline.pipeline import Pipeline


def res(correct=None, error=None, model=None) -> ItemResult:
    details = {"model": model} if model else {}
    return ItemResult(item_id="x", system="s", correct=correct, error=error, details=details)


# --- difficulty from tier outcomes ---------------------------------------------


@pytest.mark.parametrize(
    "small,medium,large,label",
    [
        (True, None, None, "easy"),
        (False, True, None, "medium"),
        (False, False, True, "hard"),
    ],
)
def test_first_tier_that_is_right_sets_difficulty(small, medium, large, label):
    got = {"small": res(small)}
    if medium is not None:
        got["medium"] = res(medium)
    if large is not None:
        got["large"] = res(large)
    d = difficulty_for(got)
    assert (d.label, d.unsolved) == (label, False)


def test_no_tier_right_is_hard_and_flagged_unsolved():
    d = difficulty_for({t: res(False) for t in ("small", "medium", "large")})
    assert (d.label, d.unsolved) == ("hard", True)


def test_error_before_a_right_answer_leaves_difficulty_unknown():
    # small timed out: medium being right can't tell easy from medium
    d = difficulty_for({"small": res(False, error="timeout"), "medium": res(True)})
    assert d.label is None
    assert "small" in d.reason and "error" in d.reason


def test_missing_tier_result_leaves_difficulty_unknown():
    d = difficulty_for({"small": res(False)})
    assert d.label is None
    assert "medium" in d.reason and "missing" in d.reason


def test_unscored_open_answer_leaves_difficulty_unknown():
    d = difficulty_for({"small": res(None)})
    assert d.label is None
    assert "unscored" in d.reason


def test_error_after_a_right_answer_does_not_matter():
    d = difficulty_for({"small": res(True), "medium": res(False, error="x")})
    assert d.label == "easy"


# --- cascade run through the eval runner (fake systems, real Runner + cache) ----


def ids(split: str, n: int, prefix="own") -> list[str]:
    out, i = [], 1
    while len(out) < n:
        if split_for(f"{prefix}-{i:03d}") == split:
            out.append(f"{prefix}-{i:03d}")
        i += 1
    return out


def mk(id, gold="18", answer_type="number", **kw) -> EvalItem:
    return EvalItem.model_validate(
        {
            "id": id,
            "app_id": kw.pop("app_id", "support_bot"),
            "input": kw.pop("input", {"text": f"question {id}"}),
            "gold": gold,
            "answer_type": answer_type,
            "task": kw.pop("task", "qa"),
            "risk": kw.pop("risk", "low"),
            "split": split_for(id),
            "source": "own",
            "licence": LICENCES["own"],
            "source_ref": "test",
            **kw,
        }
    )


class FakeTier:
    """Answers each item from a script keyed by item id: '18' right, else wrong;
    an Exception -> error answer. Records which items it saw."""

    def __init__(self, name, script=None, default="0"):
        self.name, self.script, self.default = name, dict(script or {}), default
        self.seen: list[str] = []

    def models(self):
        return [f"model-{self.name}"]

    async def answer(self, req):
        item_id = req.text.split()[1]
        self.seen.append(item_id)
        got = self.script.get(item_id, self.default)
        if isinstance(got, Exception):
            return Answer(answer=None, error=str(got))
        return Answer(answer=got)


async def no_sleep(_s):
    pass


def tiers(plain=None, rag=None):
    plain = plain or {t: FakeTier(t) for t in ("small", "medium", "large")}
    rag = rag or {t: FakeTier(f"{t}_rag") for t in ("small", "medium", "large")}
    return plain, rag, (lambda tier, retrieve: (rag if retrieve else plain)[tier])


def make_runner(tmp_path):
    return lambda systems: Runner(
        systems, DiskCache(tmp_path / "cache"), root=tmp_path, sleep=no_sleep
    )


async def test_cascade_stops_at_first_right_tier(tmp_path):
    a, b, c = ids("train", 3)
    plain, _, pick = tiers(
        {
            "small": FakeTier("small", {a: "18"}),
            "medium": FakeTier("medium", {b: "18"}),
            "large": FakeTier("large", {c: "18"}),
        }
    )
    out = await label_run([mk(a), mk(b), mk(c)], pick, make_runner(tmp_path))
    assert plain["small"].seen == [a, b, c]
    assert plain["medium"].seen == [b, c]  # a was easy: medium never called
    assert plain["large"].seen == [c]
    assert set(out[c]) == {"small", "medium", "large"} and set(out[a]) == {"small"}


async def test_test_split_items_never_reach_a_model(tmp_path):
    (tr,), tests = ids("train", 1), ids("test", 3)
    plain, rag, pick = tiers()
    out = await label_run([mk(i) for i in [*tests, tr]], pick, make_runner(tmp_path))
    seen = {i for s in [*plain.values(), *rag.values()] for i in s.seen}
    assert seen == {tr}
    assert set(out) == {tr}


async def test_tampered_split_field_is_still_treated_as_test(tmp_path):
    # the split is re-derived from the id, so a hand-edited 'train' can't leak
    (te,) = ids("test", 1)
    item = mk(te).model_copy(update={"split": "train"})
    assert excluded_reason(item) == "test split"
    plain, _, pick = tiers()
    assert await label_run([item], pick, make_runner(tmp_path)) == {}
    assert plain["small"].seen == []


async def test_image_and_doc_items_are_skipped(tmp_path):
    a, b, c = ids("train", 3)
    img = mk(a, input={"text": f"question {a}", "image": "x.png"})
    doc = mk(b, input={"text": f"question {b}", "document": "x.pdf"})
    assert excluded_reason(img) == "image input"
    assert excluded_reason(doc) == "document input"
    plain, _, pick = tiers()
    out = await label_run([img, doc, mk(c)], pick, make_runner(tmp_path))
    assert set(out) == {c} and plain["small"].seen[0] == c


async def test_kb_items_run_with_retrieval(tmp_path):
    a, b = ids("train", 2)
    plain, rag, pick = tiers()
    await label_run([mk(a, needs_retrieval=True), mk(b)], pick, make_runner(tmp_path))
    assert rag["small"].seen == [a] and plain["small"].seen == [b]


async def test_error_stops_the_cascade_and_is_retried_next_run(tmp_path):
    (a,) = ids("train", 1)
    small = FakeTier("small", {a: TimeoutError("30 s budget")})
    plain, _, pick = tiers(
        {"small": small, "medium": FakeTier("medium"), "large": FakeTier("large")}
    )
    out = await label_run([mk(a)], pick, make_runner(tmp_path))
    assert out[a]["small"].error and plain["medium"].seen == []
    small.script[a] = "18"  # second run: the failed call was not cached
    out = await label_run([mk(a)], pick, make_runner(tmp_path))
    assert out[a]["small"].correct is True and small.seen == [a, a]


async def test_rerun_is_served_from_cache(tmp_path):
    (a,) = ids("train", 1)
    plain, _, pick = tiers()
    await label_run([mk(a)], pick, make_runner(tmp_path))
    out = await label_run([mk(a)], pick, make_runner(tmp_path))
    assert plain["small"].seen == [a]  # once only
    assert all(r.cached for r in out[a].values())


# --- dataset rows + label report ---------------------------------------------


RIGHT, WRONG = res(True), res(False)


def by_id(rows):
    return {r["id"]: r for r in rows}


def test_fallback_answer_keeps_the_tier_label_but_is_recorded(config):
    # the router picks a tier; when the main model fails, a fallback serves that
    # tier in production too. So the label is per tier, and the model is kept.
    a, b = ids("train", 2)
    small, medium = config.tiers["small"], config.tiers["medium"]
    results = {
        a: {"small": res(True, model="some-fallback-model")},
        b: {"small": res(False, model=small), "medium": res(True, model=medium)},
    }
    rows, report = build_dataset([mk(a), mk(b)], results, config)
    r = by_id(rows)
    assert r[a]["labels"]["difficulty"] == "easy"
    assert r[a]["answered_by"] == {"small": "some-fallback-model"}
    assert r[b]["answered_by"] == {"small": small, "medium": medium}
    assert report["fallback_answers"] == {"small": 1}


def test_model_unknown_for_errors_is_not_a_fallback(config):
    (a,) = ids("train", 1)
    rows, report = build_dataset([mk(a)], {a: {"small": res(False, error="timeout")}}, config)
    assert rows[0]["answered_by"] == {"small": None}
    assert report["fallback_answers"] == {}


def test_answers_without_a_model_are_counted_not_hidden(config):
    # e.g. an old cache entry: can't tell main from fallback, so it is reported
    (a,) = ids("train", 1)
    _, report = build_dataset([mk(a)], {a: {"small": res(True)}}, config)
    assert report["fallback_answers"] == {}
    assert report["model_unknown"] == {"small": 1}


def test_hand_check_overrides_difficulty_and_is_reported(config):
    # e.g. every tier answered right but exact match failed on a sentence gold
    a, b = ids("train", 2)
    results = {a: {t: WRONG for t in TIERS}, b: {"small": res(None)}}
    fixes = {a: {"difficulty": "easy", "why": "gold is a sentence"}}
    rows, report = build_dataset([mk(a), mk(b)], results, config, overrides=fixes)
    r = by_id(rows)
    assert (r[a]["labels"]["difficulty"], r[a]["unsolved"]) == ("easy", False)
    assert r[a]["label_source"]["difficulty"] == "hand check"
    assert r[a]["difficulty_reason"] == "hand check: gold is a sentence"
    assert r[b]["labels"]["difficulty"] is None  # untouched
    assert report["hand_checked"] == 1 and report["unsolved"] == 0


def test_bad_hand_check_label_is_rejected(config):
    (a,) = ids("train", 1)
    with pytest.raises(ValueError):
        build_dataset([mk(a)], {}, config, overrides={a: {"difficulty": "trivial", "why": "x"}})


def test_rows_carry_every_head_from_metadata(config):
    (a,) = ids("train", 1)
    item = mk(a, task="calc", risk="high", needs_tool="calculator", needs_retrieval=False)
    rows, _ = build_dataset([item], {a: {"small": WRONG, "medium": RIGHT}}, config)
    (row,) = rows
    assert row["text"] == f"question {a}"
    assert row["labels"] == {
        "difficulty": "medium",
        "risk": "high",
        "task": "calc",
        "needs_tool": "calculator",
        "needs_retrieval": False,
    }
    assert set(row["label_source"].values()) == {"metadata"} | {"small-model trick"}
    assert row["tiers"] == {"small": "wrong", "medium": "right"}


def test_heads_without_metadata_use_the_eval_set_default(config):
    # authors set needs_tool / needs_retrieval only where they apply; absent = default
    a, b = ids("train", 2)
    calc = mk(a, input={"text": "What is 12 * 7?"})  # no needs_tool / needs_retrieval keys
    plain = mk(b, input={"text": "Tell me a fun fact about owls"})
    rows, report = build_dataset([calc, plain], {a: {"small": RIGHT}, b: {"small": RIGHT}}, config)
    r = by_id(rows)
    assert (r[a]["labels"]["needs_tool"], r[a]["label_source"]["needs_tool"]) == ("none", "default")
    assert r[b]["labels"]["needs_retrieval"] is False
    assert r[b]["label_source"]["needs_retrieval"] == "default"
    assert report["label_source"]["needs_tool"] == {"default": 2}


def test_default_labels_the_rules_disagree_with_go_to_spot_check(config):
    a, b = ids("train", 2)
    calc = mk(a, input={"text": "What is 12 * 7?"})  # rules say calculator, default none
    plain = mk(b, input={"text": "Tell me a fun fact about owls"})  # rules agree: none
    _, report = build_dataset([calc, plain], {a: {"small": RIGHT}, b: {"small": RIGHT}}, config)
    assert report["spot_check"] == [
        {"id": a, "head": "needs_tool", "label": "none", "rules": "calculator"}
    ]


def test_explicit_metadata_is_never_overridden_by_rules(config):
    (a,) = ids("train", 1)
    item = mk(a, input={"text": "Tell me a fun fact about owls"}, needs_tool="calculator")
    rows, report = build_dataset([item], {a: {"small": RIGHT}}, config)
    assert rows[0]["labels"]["needs_tool"] == "calculator"
    assert report["spot_check"] == []


def test_rules_agreement_is_reported_per_head(config):
    a, b = ids("train", 2)
    agree = mk(a, input={"text": "What is 12 * 7?"}, needs_tool="calculator")
    differ = mk(b, input={"text": "Tell me a fun fact about owls"}, needs_tool="calculator")
    _, report = build_dataset([agree, differ], {a: {"small": RIGHT}, b: {"small": RIGHT}}, config)
    assert report["rules_agree"]["needs_tool"] == {"checked": 2, "agree": 1}


def test_unsolved_and_unknown_difficulty_are_kept_and_counted(config):
    a, b, c = ids("train", 3)
    results = {
        a: {t: WRONG for t in TIERS},
        b: {"small": res(False, error="timeout")},
        # c: never ran (missing)
    }
    rows, report = build_dataset([mk(a), mk(b), mk(c)], results, config)
    r = by_id(rows)
    assert (r[a]["labels"]["difficulty"], r[a]["unsolved"]) == ("hard", True)
    assert r[b]["labels"]["difficulty"] is None  # masked for training, other heads kept
    assert r[b]["labels"]["risk"] == "low"
    assert r[c]["labels"]["difficulty"] is None
    assert report["unsolved"] == 1
    assert report["difficulty_unknown"] == {"small: error": 1, "small: missing": 1}
    assert report["tier_outcomes"]["small"] == {"error": 1, "missing": 1, "wrong": 1}


def test_label_distribution_is_reported(config):
    a, b, c, d = ids("train", 4)
    results = {
        a: {"small": RIGHT},
        b: {"small": RIGHT},
        c: {"small": WRONG, "medium": RIGHT},
        d: {t: WRONG for t in TIERS},
    }
    items = [mk(a), mk(b, risk="high"), mk(c, task="calc"), mk(d)]
    _, report = build_dataset(items, results, config)
    dist = report["distribution"]
    assert dist["difficulty"] == {"easy": 2, "hard": 1, "medium": 1}
    assert dist["risk"] == {"high": 1, "low": 3}
    assert dist["task"] == {"calc": 1, "qa": 3}
    assert report["rows"] == 4


def test_excluded_items_are_counted_by_reason_and_never_in_rows(config):
    (tr,), tests = ids("train", 1), ids("test", 2)
    (img,) = ids("train", 1, prefix="img")
    items = [mk(tr), *[mk(t) for t in tests], mk(img, input={"text": "q", "image": "x.png"})]
    # results for a test item (e.g. a stale cache) must still not make a row
    results = {tr: {"small": RIGHT}, tests[0]: {"small": RIGHT}}
    rows, report = build_dataset(items, results, config)
    assert [r["id"] for r in rows] == [tr]
    assert report["excluded"] == {"image input": 1, "test split": 2}
    assert report["items_seen"] == 4


def test_write_refuses_a_test_item(tmp_path):
    (te,) = ids("test", 1)
    with pytest.raises(LeakError):
        write_dataset([{"id": te}], {}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_output_is_deterministic(config, tmp_path):
    names = ids("train", 6)
    items = [mk(n, risk=random.Random(i).choice(["low", "high"])) for i, n in enumerate(names)]
    results = {
        n: {"small": RIGHT if i % 2 else WRONG, "medium": RIGHT} for i, n in enumerate(names)
    }
    rows, report = build_dataset(items, results, config)
    p1 = write_dataset(rows, report, tmp_path / "one")
    shuffled = items[:]
    random.Random(7).shuffle(shuffled)
    rows2, report2 = build_dataset(shuffled, dict(reversed(results.items())), config)
    p2 = write_dataset(rows2, report2, tmp_path / "two")
    for a, b in zip(p1, p2, strict=True):
        assert a.read_bytes() == b.read_bytes()
    lines = p1[0].read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["id"] for x in lines] == sorted(names)


# --- real tier systems + CLI (fake registry, no DB, no quota) ------------------


def test_plain_tiers_share_the_fixed_baselines_cache(config, registry):
    pick = make_pick(Pipeline(config, registry, None), config)
    assert [pick(t, False).name for t in TIERS] == ["fixed_b", "fixed_medium", "fixed_a"]
    plan = pick("medium", False).plan(has_doc=False, has_image=False)
    assert [(n.type, n.tier) for n in plan.nodes] == [("generate", "medium")]


def test_kb_tiers_retrieve_before_answering(config, registry):
    pick = make_pick(Pipeline(config, registry, None), config)
    s = pick("small", True)
    assert s.name == "label_small_rag"
    nodes = s.plan(has_doc=False, has_image=False).nodes
    assert [(n.type, n.tier) for n in nodes] == [("retrieve", None), ("generate", "small")]
    assert nodes[1].deps == ["retrieve"]


async def test_dry_run_cli_writes_train_only_dataset(tmp_path, capsys):
    out = tmp_path / "out"
    code = await amain(
        ["--dry-run", "--limit", "8", "--out", str(out), "--cache", str(tmp_path / "c")]
    )
    assert code == 0
    rows = [
        json.loads(x) for x in (out / "labels_v1.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert rows and all(split_for(r["id"]) == "train" for r in rows)
    report = json.loads((out / "labels_v1.report.json").read_text(encoding="utf-8"))
    assert report["rows"] == len(rows) and "tiers" in report
    assert "difficulty" in capsys.readouterr().out


async def test_real_run_without_db_refuses(capsys):
    assert await amain(["--no-db", "--limit", "1"]) == 2
    assert "needs the database" in capsys.readouterr().err


# --- T-07.02 v2: live-answer items and a separate training-items file -----------


async def test_live_answer_items_never_reach_a_model(tmp_path):
    """web_search / clock answers change over time: no fixed gold to grade, so no calls."""
    a, b, c = ids("train", 3)
    plain, rag, pick = tiers()
    items = [mk(a), mk(b, needs_tool="web_search"), mk(c, needs_tool="clock")]
    out = await label_run(items, pick, make_runner(tmp_path))
    seen = {i for s in [*plain.values(), *rag.values()] for i in s.seen}
    assert seen == {a}
    assert out[b] == {} and out[c] == {}


def test_live_answer_rows_keep_other_heads_with_difficulty_masked(config):
    (a,) = ids("train", 1)
    rows, report = build_dataset([mk(a, needs_tool="clock")], {a: {}}, config)
    (row,) = rows
    assert row["labels"]["difficulty"] is None
    assert row["labels"]["needs_tool"] == "clock"
    assert row["label_source"]["difficulty"] == "live answer"
    assert row["difficulty_reason"].startswith("live answer")
    assert report["difficulty_unknown"] == {row["difficulty_reason"]: 1}


async def test_cli_reads_items_from_another_file(tmp_path):
    own = ids("train", 2, prefix="trn-x")
    path = tmp_path / "extra.jsonl"
    lines = [mk(i).model_dump_json(exclude_unset=True) for i in own]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    code = await amain(
        [
            "--dry-run",
            "--set",
            str(path),
            "--name",
            "extra",
            "--out",
            str(out),
            "--cache",
            str(tmp_path / "c"),
        ]  # fmt: skip
    )
    assert code == 0
    rows = (out / "extra.jsonl").read_text(encoding="utf-8").splitlines()
    assert sorted(json.loads(r)["id"] for r in rows) == sorted(own)


# --- D77: a stand-in model for one tier (labels only) ----------------------------


def test_tier_model_override_swaps_model_and_drops_that_tiers_fallbacks(config):
    from neuroroute.labels import with_tier_model

    alt = next(m.id for m in config.models if m.fallback_only and m.tier == "medium")
    out = with_tier_model(config, "medium", alt)
    assert out.tiers["medium"] == alt
    assert out.fallbacks.get("medium", []) == []  # no silent fallback: a failure stays unknown
    assert out.tiers["small"] == config.tiers["small"]
    assert config.tiers["medium"] != alt  # original untouched


def test_tier_model_override_rejects_unknown_model(config):
    from neuroroute.labels import with_tier_model

    with pytest.raises(ValueError):
        with_tier_model(config, "medium", "nope/model")


def test_cli_tier_model_flag_parses(tmp_path):
    from neuroroute.labels import parse_tier_model

    assert parse_tier_model("medium=qwen/qwen3.8-27b") == ("medium", "qwen/qwen3.8-27b")
    with pytest.raises(ValueError):
        parse_tier_model("tiny=x")


# --- test-split difficulty, for scoring only (never training) ----------------------


async def test_test_split_run_labels_only_test_items(tmp_path):
    (tr,) = ids("train", 1)
    (te,) = ids("test", 1)
    items = [mk(tr, split="train"), mk(te, split="test")]
    _, _, pick = tiers()
    out = await label_run(items, pick, make_runner(tmp_path), split="test")
    assert set(out) == {te}


def test_test_split_rows_never_go_to_training_data(config, tmp_path):
    from neuroroute.labels import OUT_DIR, LeakError, write_dataset

    (te,) = ids("test", 1)
    rows, report = build_dataset([mk(te, split="test")], {te: {}}, config, split="test")
    assert [r["id"] for r in rows] == [te]
    with pytest.raises(LeakError):
        write_dataset(rows, report, tmp_path)  # default: training rows only
    with pytest.raises(LeakError):
        write_dataset(rows, report, OUT_DIR, split="test")  # never under training/data
    data, _ = write_dataset(rows, report, tmp_path / "eval", "t", split="test")
    assert data.is_file()
