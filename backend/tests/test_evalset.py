"""T-06.01: eval set format, loader, validator and seeded split."""

import json
from pathlib import Path

import pytest

from neuroroute.evalset import (
    DEFAULT_SET,
    LICENCES,
    EvalSetError,
    load_eval_set,
    split_for,
    split_items,
)

APPS = {"ar_assistant", "venturexr_tutor", "support_bot"}


def item(**over) -> dict:
    base = {
        "id": "own-001",
        "app_id": "support_bot",
        "input": {"text": "How much is the fee?"},
        "gold": "Rs 4,999",
        "answer_type": "short",
        "task": "qa",
        "risk": "low",
        "needs_tool": "none",
        "needs_retrieval": True,
        "source": "own",
        "licence": LICENCES["own"],
        "source_ref": "kb/support_bot/training-program-faq.md",
    }
    base.update(over)
    base.setdefault("split", split_for(base["id"]))
    if base["split"] is None:
        del base["split"]
    return base


def write(tmp_path: Path, rows: list, raw: str | None = None) -> Path:
    p = tmp_path / "set.jsonl"
    p.write_text(
        raw if raw is not None else "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    return p


def load(tmp_path, rows, **kw):
    return load_eval_set(write(tmp_path, rows), apps=APPS, root=tmp_path, **kw)


def test_valid_item_loads(tmp_path):
    items = load(tmp_path, [item()])
    assert items[0].id == "own-001" and items[0].split in ("train", "test")


def test_blank_lines_are_ignored(tmp_path):
    raw = "\n" + json.dumps(item()) + "\n\n"
    assert len(load_eval_set(write(tmp_path, [], raw), apps=APPS, root=tmp_path)) == 1


def test_empty_file_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="empty"):
        load_eval_set(write(tmp_path, [], "\n  \n"), apps=APPS, root=tmp_path)


def test_missing_file_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="not found"):
        load_eval_set(tmp_path / "nope.jsonl", apps=APPS)


def test_bad_json_names_line(tmp_path):
    raw = json.dumps(item()) + "\n{not json\n"
    with pytest.raises(EvalSetError, match="line 2"):
        load_eval_set(write(tmp_path, [], raw), apps=APPS, root=tmp_path)


def test_non_object_line_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="line 1"):
        load_eval_set(write(tmp_path, [], "[1, 2]\n"), apps=APPS, root=tmp_path)


@pytest.mark.parametrize("field", ["id", "gold", "split", "task", "source", "licence", "input"])
def test_missing_required_field(tmp_path, field):
    row = item()
    row.pop(field)
    with pytest.raises(EvalSetError, match="line 1"):
        load(tmp_path, [row])


def test_unknown_field_rejected(tmp_path):
    with pytest.raises(EvalSetError):
        load(tmp_path, [item(extra="x")])


@pytest.mark.parametrize("gold", ["", "   "])
def test_empty_gold_rejected(tmp_path, gold):
    with pytest.raises(EvalSetError, match="gold"):
        load(tmp_path, [item(gold=gold)])


def test_duplicate_ids_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="duplicate id 'own-001'"):
        load(tmp_path, [item(), item()])


@pytest.mark.parametrize("bad_id", ["Own-001", "own 1", "own-1", ""])
def test_bad_id_format(tmp_path, bad_id):
    with pytest.raises(EvalSetError):
        load(tmp_path, [item(id=bad_id, split="train")])


@pytest.mark.parametrize(
    "field,value",
    [
        ("task", "translate"),
        ("answer_type", "essay"),
        ("risk", "medium"),
        ("needs_tool", "browser"),
        ("split", "dev"),
        ("source", "wikipedia"),
    ],
)
def test_unknown_enum_values(tmp_path, field, value):
    with pytest.raises(EvalSetError):
        load(tmp_path, [item(**{field: value})])


def test_code_task_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="code"):
        load(tmp_path, [item(task="code")])


def test_unknown_input_type_rejected(tmp_path):
    with pytest.raises(EvalSetError):
        load(tmp_path, [item(input={"text": "hi", "video": "a.mp4"})])


def test_input_needs_some_content(tmp_path):
    with pytest.raises(EvalSetError, match="input"):
        load(tmp_path, [item(input={})])


def test_unknown_app_rejected(tmp_path):
    with pytest.raises(EvalSetError, match="unknown app_id 'chess_bot'"):
        load(tmp_path, [item(app_id="chess_bot")])


def test_wrong_licence_for_source(tmp_path):
    with pytest.raises(EvalSetError, match="licence"):
        load(tmp_path, [item(licence="CC0")])


def test_number_gold_must_be_number(tmp_path):
    with pytest.raises(EvalSetError, match="number"):
        load(tmp_path, [item(answer_type="number", gold="eighteen")])


def test_number_gold_accepts_commas_and_decimals(tmp_path):
    assert load(tmp_path, [item(answer_type="number", gold="57,500.5")])


def test_choice_gold_must_be_letter(tmp_path):
    with pytest.raises(EvalSetError, match="choice"):
        load(tmp_path, [item(answer_type="choice", gold="E")])


def test_split_mismatch_is_leak(tmp_path):
    wrong = "test" if split_for("own-001") == "train" else "train"
    with pytest.raises(EvalSetError, match="split"):
        load(tmp_path, [item(split=wrong)])


def test_file_ref_must_exist(tmp_path):
    with pytest.raises(EvalSetError, match="not found"):
        load(tmp_path, [item(input={"text": "sum up", "document": "docs/missing.md"})])


def test_file_ref_cannot_escape_root(tmp_path):
    with pytest.raises(EvalSetError, match="outside"):
        load(tmp_path, [item(input={"text": "x", "document": "../secret.md"})])


def test_file_ref_ok(tmp_path):
    (tmp_path / "doc.md").write_text("# hi", encoding="utf-8")
    items = load(tmp_path, [item(input={"text": "sum up", "document": "doc.md"})])
    assert items[0].input.document == "doc.md"


# --- split ------------------------------------------------------------------


def test_split_is_deterministic():
    assert [split_for(f"own-{i:03d}") for i in range(50)] == [
        split_for(f"own-{i:03d}") for i in range(50)
    ]


def test_split_depends_only_on_id():
    # Adding items never moves an old item (SPEC-07 reuses this split).
    a = {f"x-{i:03d}": split_for(f"x-{i:03d}") for i in range(10)}
    for i in range(10, 400):
        split_for(f"x-{i:03d}")
    assert a == {k: split_for(k) for k in a}


def test_split_ratio_roughly_held():
    test = sum(split_for(f"own-{i:03d}") == "test" for i in range(1000))
    assert 330 < test < 470  # TEST_FRACTION = 0.4


def test_split_items_no_overlap(tmp_path):
    rows = [item(id=f"own-{i:03d}") for i in range(40)]
    train, test = split_items(load(tmp_path, rows))
    assert train and test
    assert not {i.id for i in train} & {i.id for i in test}
    assert len(train) + len(test) == 40


# --- the real file ----------------------------------------------------------


def test_shipped_eval_set_is_valid():
    items = load_eval_set(DEFAULT_SET)
    assert 280 <= len(items) <= 320  # T-06.06: ~300
    assert {i.app_id for i in items} == APPS
    assert {i.source for i in items} >= {"gsm8k", "mmlu", "own"}
    public = sum(i.source != "own" for i in items) / len(items)
    assert 0.3 <= public <= 0.5  # D13: ~40% public
    train, test = split_items(items)
    assert len(test) >= 25 and len(train) >= 40
    assert any(i.risk == "high" for i in test)


def test_shipped_set_covers_d13_mix():
    """T-06.06: RAG, tool, high-risk, doc and image items in both splits, per app."""
    items = load_eval_set(DEFAULT_SET)
    for split in ("train", "test"):
        part = [i for i in items if i.split == split]
        assert sum(i.needs_retrieval for i in part) >= 20, split
        assert sum(i.needs_tool != "none" for i in part) >= 20, split
        assert sum(i.risk == "high" for i in part) >= 10, split
        assert any(i.input.image for i in part) and any(i.input.document for i in part), split
    for app in APPS:
        assert sum(i.app_id == app and i.source == "own" for i in items) >= 50, app


def test_first_97_items_are_frozen():
    """Growing the set must not change or re-split the v1 items (ids + splits)."""
    items = {i.id: i for i in load_eval_set(DEFAULT_SET)}
    v1 = [f"gsm8k-{n:03d}" for n in range(1, 21)] + [f"mmlu-{n:03d}" for n in range(1, 21)]
    assert all(i in items for i in v1)
    assert items["gsm8k-001"].source_ref == "openai/gsm8k main test row 0"
    assert items["mmlu-020"].source_ref.startswith("cais/mmlu college_medicine")
    assert items["mmlu-021"].source_ref.startswith("cais/mmlu high_school_mathematics")
    assert sum(i.split == "test" for i in items.values() if i.id in v1) == sum(
        split_for(i) == "test" for i in v1
    )
