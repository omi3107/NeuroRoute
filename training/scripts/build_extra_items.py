"""Build training/data/extra_items_v1.jsonl: train-only items to grow the label set (T-07.02 v2).

Kept apart from eval/data/eval_set_v1.jsonl so the SPEC-06 benchmark doesn't change.
Every id is chosen so split_for(id) == "train": no test item is created or touched.

- MMLU (cais/mmlu, MIT): harder subjects the eval set doesn't use (aim: medium/hard labels).
- GSM8K (openai/gsm8k, MIT): test rows 60-259 (the eval set uses 0-59); the 30 with
  the longest worked solutions (most steps).
- Own (CC BY 4.0): training/data/own_extra_items_v1.jsonl (high risk, summarize,
  chat, web_search, clock, multi-step maths).

Run from backend/: uv run python ../training/scripts/build_extra_items.py [--v2]
Same inputs -> same file.
"""

import json
import re
from pathlib import Path

import httpx
from neuroroute.evalset import LICENCES, load_eval_set, split_for

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "extra_items_v1.jsonl"
ROWS = "https://datasets-server.huggingface.co/rows"

MMLU = [  # (subject, rows, app_id)
    ("college_mathematics", 14, "venturexr_tutor"),
    ("abstract_algebra", 12, "venturexr_tutor"),
    ("formal_logic", 12, "venturexr_tutor"),
    ("college_physics", 12, "venturexr_tutor"),
    ("high_school_physics", 10, "venturexr_tutor"),
    ("econometrics", 10, "support_bot"),
]
# v2 (D75): more rows from the subjects that gave the most medium/hard labels in v1
# (about 40% non-easy). Rows start after the ones v1 used.
MMLU_V2 = [  # (subject, first row, rows, app_id)
    ("abstract_algebra", 12, 60, "venturexr_tutor"),
    ("college_mathematics", 14, 60, "venturexr_tutor"),
    ("formal_logic", 12, 80, "venturexr_tutor"),
]
OUT_V2 = DATA / "extra_items_v2.jsonl"
GSM8K_ROWS = (60, 260)
GSM8K_KEEP = 30


def rows(dataset: str, config: str, offset: int, n: int) -> list[dict]:
    out = []
    while n > 0:
        take = min(n, 100)
        r = httpx.get(
            ROWS,
            params={"dataset": dataset, "config": config, "split": "test",
                    "offset": offset, "length": take},
            timeout=60,
        )  # fmt: skip
        r.raise_for_status()
        got = r.json()["rows"]
        assert len(got) == take, f"{dataset}/{config}: got {len(got)} rows"
        out += got
        offset, n = offset + take, n - take
    return out


def mmlu(spec=None) -> list[dict]:
    items = []
    for subject, first, count, app in spec or [(s, 0, n, a) for s, n, a in MMLU]:
        for row in rows("cais/mmlu", subject, first, count):
            r = row["row"]
            opts = "\n".join(f"{'ABCD'[i]}. {c}" for i, c in enumerate(r["choices"]))
            items.append(
                {
                    "app_id": app,
                    "input": {"text": f"{r['question']}\n\n{opts}\n\nAnswer with the letter only."},
                    "gold": "ABCD"[r["answer"]],
                    "answer_type": "choice",
                    "task": "qa",
                    "risk": "low",
                    "source": "mmlu",
                    "source_ref": f"cais/mmlu {subject} test row {row['row_idx']}",
                }
            )
    return items


def gsm8k() -> list[dict]:
    start, end = GSM8K_ROWS
    got = rows("openai/gsm8k", "main", start, end - start)
    steps = lambda row: len(row["row"]["answer"].strip().splitlines())  # noqa: E731
    hardest = sorted(got, key=lambda row: (-steps(row), row["row_idx"]))[:GSM8K_KEEP]
    items = []
    for row in sorted(hardest, key=lambda row: row["row_idx"]):
        q, a = row["row"]["question"], row["row"]["answer"]
        final = re.search(r"####\s*(.+)$", a.strip()).group(1).strip().replace(",", "")
        items.append(
            {
                "app_id": "venturexr_tutor",
                "input": {"text": q},
                "gold": final,
                "answer_type": "number",
                "task": "calc",
                "risk": "low",
                "needs_tool": "calculator",
                "source": "gsm8k",
                "source_ref": f"openai/gsm8k main test row {row['row_idx']}",
            }
        )
    return items


def own() -> list[dict]:
    lines = (DATA / "own_extra_items_v1.jsonl").read_text(encoding="utf-8").splitlines()
    return [{**json.loads(x), "source": "own"} for x in lines if x.strip()]


def with_train_ids(items: list[dict], prefix: str) -> list[dict]:
    """Next id whose seeded split is train; test-hashing ids are skipped, never used."""
    out, n = [], 0
    for it in items:
        while True:
            n += 1
            id_ = f"{prefix}-{n:03d}"
            if split_for(id_) == "train":
                break
        out.append({"id": id_, **it, "split": "train", "licence": LICENCES[it["source"]]})
    return out


def write(items: list[dict], out: Path, others: list[Path]) -> None:
    out.write_text(
        "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items),
        encoding="utf-8",
        newline="\n",
    )
    checked = load_eval_set(out)  # schema + split validation
    seen = {i.input.text for i in load_eval_set()}
    seen |= {i.input.text for p in others for i in load_eval_set(p)}
    ids = {i.id for p in others for i in load_eval_set(p)}
    dup = [i.id for i in checked if i.input.text in seen or i.id in ids]
    assert not dup, f"already used: {dup}"
    assert all(split_for(i.id) == "train" for i in checked)
    print(f"wrote {len(checked)} items to {out}")


def main() -> None:
    import sys

    if "--v2" in sys.argv:
        write(with_train_ids(mmlu(MMLU_V2), "mmlu-t3"), OUT_V2, [OUT])
        return
    items = (
        with_train_ids(mmlu(), "mmlu-t2")
        + with_train_ids(gsm8k(), "gsm8k-t2")
        + with_train_ids(own(), "own-t2")
    )
    OUT.write_text(
        "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items),
        encoding="utf-8",
        newline="\n",
    )
    checked = load_eval_set(OUT)  # schema + split validation
    eval_texts = {i.input.text for i in load_eval_set()}
    dup = [i.id for i in checked if i.input.text in eval_texts]
    assert not dup, f"already in the eval set: {dup}"
    assert all(split_for(i.id) == "train" for i in checked)
    print(f"wrote {len(checked)} items to {OUT}")


if __name__ == "__main__":
    main()
