"""Export a trained estimator to ONNX for the backend (T-07.03, §10b).

From training/:
    uv run python -m nr_train.export                     # v4 model -> backend/models/estimator
    uv run python -m nr_train.export --src models/estimator_v2 --no-int8

Writes model.onnx (int8 by default: smaller, faster on CPU), tokenizer.json and
heads.json (head order, classes, max_len, temperatures). The backend loads them
with onnxruntime (neuroroute.pipeline.classifier). model.onnx + tokenizer.json are
tracked by Git LFS (D81); re-export and commit them to ship a new model.
"""

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

import torch
from torch import nn

from nr_train import data, model

REPO = Path(__file__).resolve().parents[3]
DEFAULT_SRC = REPO / "training/models/estimator_v4"  # D77
DEFAULT_OUT = REPO / "backend/models/estimator"


class _Logits(nn.Module):
    """ONNX needs plain tensor outputs: one logits tensor per head, in head order."""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, input_ids, attention_mask):
        out = self.net(input_ids, attention_mask)
        return tuple(out[h] for h in data.HEADS)


def export(src: Path, out: Path, *, quantize: bool = True, opset: int = 17) -> Path:
    src, out = Path(src), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    net, tok = model.load(src, device="cpu")
    net.encoder.config._attn_implementation = "eager"  # plain ops for the exporter
    wrapper = _Logits(net).eval()
    sample = tok(["a short sample question?"], return_tensors="pt")
    with tempfile.TemporaryDirectory() as tmp:
        fp32 = Path(tmp) / "model_fp32.onnx"
        torch.onnx.export(
            wrapper,
            (sample["input_ids"], sample["attention_mask"]),
            str(fp32),
            input_names=["input_ids", "attention_mask"],
            output_names=list(data.HEADS),
            dynamic_axes={
                "input_ids": {0: "batch", 1: "seq"},
                "attention_mask": {0: "batch", 1: "seq"},
                **{h: {0: "batch"} for h in data.HEADS},
            },
            opset_version=opset,
            dynamo=False,
        )
        if quantize:
            from onnxruntime.quantization import QuantType, quantize_dynamic

            quantize_dynamic(str(fp32), str(out / "model.onnx"), weight_type=QuantType.QInt8)
        else:
            shutil.copy(fp32, out / "model.onnx")
    shutil.copy(src / "tokenizer.json", out / "tokenizer.json")
    meta = json.loads((src / "heads.json").read_text(encoding="utf-8"))
    meta["int8"] = quantize
    (out / "heads.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--src", type=Path, default=DEFAULT_SRC)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--no-int8", action="store_true")
    a = p.parse_args(argv)
    out = export(a.src, a.out, quantize=not a.no_int8)
    size = (out / "model.onnx").stat().st_size / 2**20
    print(f"exported {a.src} -> {out} ({size:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
