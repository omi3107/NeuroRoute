"""Download the local fallback re-ranker (D27): ms-marco MiniLM-L6 cross-encoder,
ONNX int8 (~23 MB) + tokenizer. Weights are not in Git (`models/` is ignored).

Run from backend/:   uv run python scripts/download_models.py
Source: https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2 (ONNX export of
cross-encoder/ms-marco-MiniLM-L6-v2, Apache-2.0).
"""

import sys
from pathlib import Path

import httpx

REPO = "https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2/resolve/main"
FILES = {"onnx/model_quantized.onnx": "model.onnx", "tokenizer.json": "tokenizer.json"}
DEST = Path(__file__).resolve().parents[1] / "models" / "ms-marco-MiniLM-L-6-v2"


def main() -> None:
    DEST.mkdir(parents=True, exist_ok=True)
    for remote, local in FILES.items():
        target = DEST / local
        if target.exists() and target.stat().st_size > 0:
            print(f"have {target}")
            continue
        tmp = target.with_suffix(target.suffix + ".part")
        with httpx.stream("GET", f"{REPO}/{remote}", follow_redirects=True, timeout=120) as r:
            if r.status_code != 200:
                sys.exit(f"download failed: {remote} (HTTP {r.status_code})")
            with tmp.open("wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
        tmp.replace(target)  # only a complete file gets the real name
        print(f"saved {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
