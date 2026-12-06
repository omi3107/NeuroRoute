"""CLI: fine-tune the multi-head estimator (T-07.02).

From training/:
    uv run python -m nr_train.train                      # full run, local GPU
    uv run python -m nr_train.train --max-steps 5        # smoke run
"""

import argparse
import json
import sys
from pathlib import Path

from nr_train import data, model

REPO = Path(__file__).resolve().parents[3]
DEFAULT_DATA = [REPO / "training/data/labels_v1.jsonl"]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", type=Path, nargs="+", default=DEFAULT_DATA)
    p.add_argument("--out", type=Path, default=REPO / model.DEFAULT_OUT)
    p.add_argument("--base", default="answerdotai/ModernBERT-base", help="HF id or local dir")
    p.add_argument("--epochs", type=int, default=10)
    p.add_argument("--batch-size", type=int, default=8)
    p.add_argument("--max-len", type=int, default=256)
    p.add_argument("--lr", type=float, default=5e-5)
    p.add_argument("--holdout", type=float, default=0.2)
    p.add_argument("--patience", type=int, default=3)
    p.add_argument("--max-steps", type=int, default=None, help="stop early (smoke run)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--device", default=None, help="cuda / cpu (default: cuda if present)")
    p.add_argument("--no-fp16", action="store_true")
    p.add_argument("--no-class-weights", action="store_true")
    a = p.parse_args(argv)

    from transformers import AutoModel, AutoTokenizer

    rows = data.load_rows(a.data)
    tokenizer = AutoTokenizer.from_pretrained(a.base)
    encoder = AutoModel.from_pretrained(a.base)
    report = model.train(
        rows,
        tokenizer,
        encoder,
        out_dir=a.out,
        epochs=a.epochs,
        batch_size=a.batch_size,
        max_len=a.max_len,
        lr=a.lr,
        holdout=a.holdout,
        class_weighting=not a.no_class_weights,
        patience=a.patience,
        max_steps=a.max_steps,
        seed=a.seed,
        device=a.device,
        fp16=not a.no_fp16,
        base=a.base,
    )
    print(json.dumps({h: v for h, v in report["heldout"].items()}, indent=1))
    print(f"peak GPU MB: {report['peak_gpu_mb']}  saved to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
