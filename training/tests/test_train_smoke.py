"""Model + training loop (T-07.02): tiny smoke runs on CPU, a few steps only."""

import json
import subprocess
from pathlib import Path

import torch
from neuroroute.evalset import split_for

from nr_train import data, model

DIFFS = ["easy", "easy", "easy", "medium", "hard"]


def _rows(n=20):
    rows, i = [], 0
    while len(rows) < n:
        id_ = f"s-{i}"
        i += 1
        if split_for(id_) != "train":
            continue
        k = len(rows)
        rows.append(
            {
                "id": id_,
                "app_id": "venturexr_tutor",
                "text": "how many is 2 + 3 ?" if k % 2 else "hello explain why",
                "labels": {
                    "difficulty": DIFFS[k % 5],
                    "needs_retrieval": k % 3 == 0,
                    "needs_tool": "calculator" if k % 2 else "none",
                    "risk": "low",
                    "task": "calc" if k % 2 else "qa",
                },
            }
        )
    return rows


def test_forward_gives_logits_per_head(tiny):
    tokenizer, encoder = tiny
    net = model.MultiHeadClassifier(encoder)
    batch = tokenizer(["what is 2 + 2 ?", "hi"], padding=True, return_tensors="pt")
    out = net(batch["input_ids"], batch["attention_mask"])
    assert set(out) == set(data.HEADS)
    for head, classes in data.HEADS.items():
        assert out[head].shape == (2, len(classes))


def test_loss_ignores_head_with_no_known_labels(tiny):
    """A batch where every difficulty is null must not give a NaN loss."""
    tokenizer, encoder = tiny
    net = model.MultiHeadClassifier(encoder)
    batch = tokenizer(["hi", "hello"], padding=True, return_tensors="pt")
    logits = net(batch["input_ids"], batch["attention_mask"])
    labels = {h: torch.tensor([0, 0]) for h in data.HEADS}
    labels["difficulty"] = torch.tensor([data.IGNORE, data.IGNORE])
    loss = model.multi_head_loss(logits, labels, weights=None)
    assert torch.isfinite(loss)


def test_smoke_run_saves_model_and_metrics(tiny, tmp_path):
    tokenizer, encoder = tiny
    report = model.train(
        _rows(),
        tokenizer,
        encoder,
        out_dir=tmp_path,
        epochs=2,
        batch_size=4,
        max_len=16,
        max_steps=3,
        device="cpu",
    )
    assert report["steps"] == 3
    assert (tmp_path / "heads.json").exists()
    assert (tmp_path / "heads.safetensors").exists()
    assert (tmp_path / "encoder" / "config.json").exists()
    assert (tmp_path / "tokenizer.json").exists()
    saved = json.loads((tmp_path / "metrics.json").read_text())
    for head in data.HEADS:
        held = saved["heldout"][head]
        assert {"model", "rules", "vs_rules"} <= set(held)
        assert held["vs_rules"] in ("better", "same", "worse", None)
        assert held["model"]["n"] == held["rules"]["n"]
    assert saved["heldout_ids"] and saved["train_rows"] + len(saved["heldout_ids"]) == 20
    assert "peak_gpu_mb" in saved
    assert saved["class_weights"]["difficulty"][0] < saved["class_weights"]["difficulty"][2]


def test_heads_json_lists_classes_in_head_order(tiny, tmp_path):
    tokenizer, encoder = tiny
    model.train(_rows(), tokenizer, encoder, out_dir=tmp_path, max_steps=1, device="cpu")
    heads = json.loads((tmp_path / "heads.json").read_text())
    assert list(heads["heads"]) == list(data.HEADS)
    assert heads["heads"]["needs_retrieval"] == [False, True]
    assert heads["max_len"] > 0


def test_saved_model_reloads_with_same_predictions(tiny, tmp_path):
    tokenizer, encoder = tiny
    rows = _rows()
    model.train(rows, tokenizer, encoder, out_dir=tmp_path, max_steps=2, device="cpu")
    net, tok = model.load(tmp_path, device="cpu")
    a = model.predict(net, tok, rows, device="cpu")
    b = model.predict(*model.load(tmp_path, device="cpu"), rows, device="cpu")
    assert a == b
    assert set(a) == set(data.HEADS)
    assert all(p in data.HEADS["difficulty"] for p in a["difficulty"])


def test_same_seed_same_result(tiny, tmp_path):
    tokenizer, _ = tiny
    from transformers import ModernBertModel

    def run(d):
        torch.manual_seed(0)
        enc = ModernBertModel(tiny[1].config)
        return model.train(_rows(), tokenizer, enc, out_dir=d, max_steps=3, device="cpu")

    a, b = run(tmp_path / "a"), run(tmp_path / "b")
    assert a["heldout"] == b["heldout"]


def test_default_output_dir_is_gitignored():
    repo = Path(__file__).resolve().parents[2]
    target = repo / model.DEFAULT_OUT / "heads.safetensors"
    rel = target.relative_to(repo).as_posix()
    r = subprocess.run(["git", "check-ignore", "-q", rel], cwd=repo)
    assert r.returncode == 0, f"{rel} is not gitignored"


def test_cli_smoke_run(tiny, tmp_path):
    """CLI end to end on a local tiny base model and a small label file."""
    from nr_train import train as cli

    tokenizer, encoder = tiny
    base = tmp_path / "base"
    encoder.save_pretrained(base)
    tokenizer.save_pretrained(base)
    labels = tmp_path / "labels.jsonl"
    labels.write_text("\n".join(json.dumps(r) for r in _rows()) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    code = cli.main(
        [
            "--data",
            str(labels),
            "--out",
            str(out),
            "--base",
            str(base),
            "--max-steps",
            "2",
            "--max-len",
            "16",
            "--device",
            "cpu",
        ]
    )
    assert code == 0
    assert json.loads((out / "metrics.json").read_text())["base"] == str(base)


def test_hub_kernels_are_off():
    """transformers 5 fetches HF Hub kernels on every .train() call: anonymous
    requests hit HF's rate limit (429) and crash the run. We don't need them."""
    import os

    import nr_train  # noqa: F401

    assert os.environ["USE_HUB_KERNELS"] == "NO"
