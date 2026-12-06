"""ONNX export (T-07.03): tiny model -> ONNX -> the backend's OnnxClassifier."""

import json

import numpy as np
import pytest
import torch
from neuroroute.pipeline.classifier import FILES, OnnxClassifier
from test_train_smoke import _rows

from nr_train import data, export, model


@pytest.fixture
def trained(tiny, tmp_path):
    tokenizer, encoder = tiny
    out = tmp_path / "trained"
    model.train(_rows(), tokenizer, encoder, out_dir=out, max_steps=2, max_len=16, device="cpu")
    return out


TEXTS = ["what is 2 + 3 ?", "hello explain why", "hi"]


def _torch_probs(trained, text):
    net, tok = model.load(trained, device="cpu")
    temps = json.loads((trained / "heads.json").read_text())["temperatures"]
    enc = tok([text], return_tensors="pt", truncation=True, max_length=16)
    with torch.no_grad():
        logits = net(enc["input_ids"], enc["attention_mask"])
    return {h: torch.softmax(logits[h][0] / temps[h], -1).tolist() for h in data.HEADS}


@pytest.mark.parametrize("quantize", [False, True])
def test_export_matches_torch_in_backend_runtime(trained, tmp_path, quantize):
    out = tmp_path / "onnx"
    export.export(trained, out, quantize=quantize)
    assert all((out / f).is_file() for f in FILES)
    clf = OnnxClassifier(out)
    for text in TEXTS:
        got, want = clf.predict(text), _torch_probs(trained, text)
        for h in data.HEADS:
            if quantize:  # int8 shifts numbers a little; the winning class stays
                assert int(np.argmax(got[h])) == int(np.argmax(want[h]))
            else:
                assert got[h] == pytest.approx(want[h], abs=1e-4)


def test_export_keeps_head_order_and_temperatures(trained, tmp_path):
    out = tmp_path / "onnx"
    export.export(trained, out, quantize=False)
    meta = json.loads((out / "heads.json").read_text())
    assert list(meta["heads"]) == list(data.HEADS)
    assert set(meta["temperatures"]) == set(data.HEADS)
    assert meta["max_len"] == 16
