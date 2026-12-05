"""Build eval/data/eval_set_v1.jsonl = public slices + own items, with split.

Public rows come verbatim from the Hugging Face datasets-server (no key):
- GSM8K (openai/gsm8k, main, test rows 0-59), MIT
- MMLU (cais/mmlu, test rows of six subjects, see MMLU), MIT
Own items: eval/data/own_items_v1.jsonl + own_items_v2.jsonl (CC BY 4.0).
New subjects are appended at the end so existing ids never change (T-06.06).

Run from backend/: uv run python ../eval/scripts/build_eval_set.py
Re-running gives the same file (fixed rows, split seeded by id).
"""

import json
import re
from pathlib import Path

import httpx

from neuroroute.evalset import DEFAULT_SET, LICENCES, load_eval_set, split_for

DATA = Path(__file__).resolve().parents[1] / "data"
ROWS = "https://datasets-server.huggingface.co/rows"

# (subject, rows, app_id): app_id is only a label (which gateway app asks).
MMLU = [
    ("high_school_computer_science", 7, "support_bot"),
    ("high_school_biology", 7, "venturexr_tutor"),
    ("college_medicine", 6, "ar_assistant"),
    # T-06.06 additions (append only: ids are numbered in this order)
    ("high_school_mathematics", 15, "venturexr_tutor"),
    ("clinical_knowledge", 15, "ar_assistant"),
    ("computer_security", 10, "support_bot"),
]


def rows(dataset: str, config: str, n: int) -> list[dict]:
    r = httpx.get(
        ROWS,
        params={"dataset": dataset, "config": config, "split": "test", "offset": 0, "length": n},
        timeout=30,
    )
    r.raise_for_status()
    out = r.json()["rows"]
    assert len(out) == n, f"{dataset}/{config}: got {len(out)} rows"
    return out


def gsm8k() -> list[dict]:
    items = []
    for row in rows("openai/gsm8k", "main", 60):
        idx, q, a = row["row_idx"], row["row"]["question"], row["row"]["answer"]
        final = re.search(r"####\s*(.+)$", a.strip()).group(1).strip().replace(",", "")
        items.append(
            {
                "id": f"gsm8k-{idx + 1:03d}",
                "app_id": "venturexr_tutor",
                "input": {"text": q},
                "gold": final,
                "answer_type": "number",
                "task": "calc",
                "risk": "low",
                "needs_tool": "calculator",
                "source": "gsm8k",
                "source_ref": f"openai/gsm8k main test row {idx}",
            }
        )
    return items


def mmlu() -> list[dict]:
    items, n = [], 0
    for subject, count, app in MMLU:
        for row in rows("cais/mmlu", subject, count):
            r = row["row"]
            n += 1
            opts = "\n".join(f"{'ABCD'[i]}. {c}" for i, c in enumerate(r["choices"]))
            items.append(
                {
                    "id": f"mmlu-{n:03d}",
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


def own() -> list[dict]:
    lines = []
    for f in ("own_items_v1.jsonl", "own_items_v2.jsonl"):
        lines += (DATA / f).read_text(encoding="utf-8").splitlines()
    return [{**json.loads(x), "source": "own"} for x in lines if x.strip()]


def main() -> None:
    out = []
    for it in gsm8k() + mmlu() + own():
        it["licence"] = LICENCES[it["source"]]
        it["split"] = split_for(it["id"])
        out.append(it)
    DEFAULT_SET.write_text(
        "".join(json.dumps(i, ensure_ascii=False) + "\n" for i in out),
        encoding="utf-8",
        newline="\n",
    )
    print(f"wrote {len(load_eval_set(DEFAULT_SET))} valid items to {DEFAULT_SET}")


if __name__ == "__main__":
    main()
