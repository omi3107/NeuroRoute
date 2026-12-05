"""Eval set: format, loader, validator and the seeded train/test split (T-06.01).

The set is one JSONL file (`eval/data/eval_set_v1.jsonl`, one item per line).
The split is stored in each item AND must equal `split_for(id)`: a hash of a
fixed seed + the id. So the split never depends on file order or size, adding
items never moves old ones (SPEC-07 reuses it), and a hand-edited split fails
validation instead of leaking a test item into tuning.

Validate from `backend/`: `uv run python -m neuroroute.evalset`
"""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from neuroroute.config import Risk
from neuroroute.pipeline.types import Task, ToolNeed

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SET = REPO_ROOT / "eval" / "data" / "eval_set_v1.jsonl"

SPLIT_SEED = "neuroroute-eval-v1"
TEST_FRACTION = 0.4

# Every allowed source and its licence (README disclosure table reads this).
LICENCES = {
    "gsm8k": "MIT",  # openai/gsm8k on Hugging Face
    "mmlu": "MIT",  # cais/mmlu (hendrycks/test)
    "own": "CC BY 4.0",  # written for NeuroRoute
}

Source = Literal["gsm8k", "mmlu", "own"]
Split = Literal["train", "test"]
AnswerType = Literal["number", "choice", "short", "open"]

_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*-\d{3,}$")
_NUMBER = re.compile(r"^-?\d[\d,]*(\.\d+)?$")


class EvalSetError(Exception):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvalInput(_Strict):
    """Same inputs as /v1/infer. File fields are paths relative to the repo root."""

    text: str | None = None
    image: str | None = None
    document: str | None = None
    audio: str | None = None

    @model_validator(mode="after")
    def _some_content(self):
        if not any((self.text or "").strip() or f for f in (self.image, self.document, self.audio)):
            raise ValueError("input needs text or a file")
        return self

    def file_refs(self) -> list[str]:
        return [f for f in (self.image, self.document, self.audio) if f]


class EvalItem(_Strict):
    id: str = Field(pattern=_ID.pattern)
    app_id: str
    input: EvalInput
    gold: str
    answer_type: AnswerType
    task: Task
    risk: Risk
    needs_tool: ToolNeed = "none"
    needs_retrieval: bool = False
    split: Split
    source: Source
    licence: str
    source_ref: str = Field(min_length=1)  # dataset row / KB file the gold comes from

    @field_validator("gold")
    @classmethod
    def _gold_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("gold answer is empty")
        return v

    @model_validator(mode="after")
    def _consistent(self):
        if self.task == "code":
            raise ValueError("task 'code' is not evaluated (code input was dropped, D54)")
        if self.licence != LICENCES[self.source]:
            raise ValueError(f"licence for {self.source} must be {LICENCES[self.source]!r}")
        if self.answer_type == "number" and not _NUMBER.match(self.gold.strip()):
            raise ValueError("number gold must be a number")
        if self.answer_type == "choice" and self.gold.strip() not in ("A", "B", "C", "D"):
            raise ValueError("choice gold must be A-D")
        if self.split != split_for(self.id):
            raise ValueError(f"split must be {split_for(self.id)!r} (seeded by id)")
        return self


def split_for(item_id: str) -> Split:
    """Fixed split from a hash of seed + id (no RNG state, no file order)."""
    h = int.from_bytes(hashlib.sha256(f"{SPLIT_SEED}:{item_id}".encode()).digest()[:8], "big")
    return "test" if h / 2**64 < TEST_FRACTION else "train"


def _app_ids() -> set[str]:
    from neuroroute.config import load_config

    return set(load_config().apps)


def load_eval_set(
    path: Path | str = DEFAULT_SET, *, apps: set[str] | None = None, root: Path | None = None
) -> list[EvalItem]:
    """Load + validate the whole file; raise EvalSetError naming the line."""
    path = Path(path)
    root = (root or REPO_ROOT).resolve()
    apps = _app_ids() if apps is None else apps
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as e:
        raise EvalSetError(f"eval set not found: {path}") from e

    items: list[EvalItem] = []
    seen: set[str] = set()
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as e:
            raise EvalSetError(f"line {n}: bad JSON ({e.msg})") from e
        if not isinstance(raw, dict):
            raise EvalSetError(f"line {n}: item must be a JSON object")
        try:
            it = EvalItem.model_validate(raw)
        except ValidationError as e:
            raise EvalSetError(f"line {n}: {e}") from e
        if it.id in seen:
            raise EvalSetError(f"line {n}: duplicate id {it.id!r}")
        seen.add(it.id)
        if it.app_id not in apps:
            raise EvalSetError(f"line {n}: unknown app_id {it.app_id!r}")
        for ref in it.input.file_refs():
            f = (root / ref).resolve()
            if not f.is_relative_to(root):
                raise EvalSetError(f"line {n}: file {ref!r} is outside the repo")
            if not f.is_file():
                raise EvalSetError(f"line {n}: file {ref!r} not found")
        items.append(it)
    if not items:
        raise EvalSetError(f"eval set is empty: {path}")
    return items


def split_items(items: list[EvalItem]) -> tuple[list[EvalItem], list[EvalItem]]:
    """(train, test). Tuning must only ever see train."""
    return [i for i in items if i.split == "train"], [i for i in items if i.split == "test"]


def main() -> int:
    try:
        items = load_eval_set(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SET)
    except EvalSetError as e:
        print(f"INVALID: {e}")
        return 1
    train, test = split_items(items)
    print(f"OK: {len(items)} items, train {len(train)}, test {len(test)}")
    for name, key in (
        ("source", "source"),
        ("app", "app_id"),
        ("task", "task"),
        ("risk", "risk"),
        ("answer_type", "answer_type"),
    ):
        print(f"  {name}: {dict(Counter(getattr(i, key) for i in items))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
