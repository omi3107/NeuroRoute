"""Multi-head classifier on ModernBERT + training loop (T-07.02, D23).

One encoder, one small linear head per Task Profile field. Loss = sum of
per-head weighted cross-entropy; unknown labels (IGNORE) are masked. fp16 on
CUDA, early stopping on the held-out part of the train split.

Saved to out_dir:
  encoder/            ModernBERT weights + config (save_pretrained)
  tokenizer.json ...  tokenizer files
  heads.safetensors   the linear heads
  heads.json          head order + classes, max_len, pooling (for T-07.03)
  metrics.json        held-out metrics per head vs the rules layer
"""

import json
import random
from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file, save_file
from torch import nn
from torch.nn import functional as F

from nr_train import data

DEFAULT_OUT = Path("training/models/estimator_v1")  # gitignored (models/)


class MultiHeadClassifier(nn.Module):
    """Encoder -> mean pooling -> one linear layer per head."""

    def __init__(self, encoder: nn.Module, heads: dict[str, list] = data.HEADS):
        super().__init__()
        self.encoder = encoder
        hidden = encoder.config.hidden_size
        self.drop = nn.Dropout(0.1)
        self.heads = nn.ModuleDict({h: nn.Linear(hidden, len(c)) for h, c in heads.items()})

    def forward(self, input_ids, attention_mask) -> dict[str, torch.Tensor]:
        hidden = self.encoder(input_ids=input_ids, attention_mask=attention_mask)[0]
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        pooled = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
        pooled = self.drop(pooled)
        return {h: layer(pooled).float() for h, layer in self.heads.items()}


def multi_head_loss(logits, labels, weights) -> torch.Tensor:
    """Sum of per-head cross-entropy. A head with no known label in the batch adds 0."""
    total = logits[next(iter(logits))].new_zeros(())
    for h, out in logits.items():
        y = labels[h]
        if not (y != data.IGNORE).any():
            continue
        w = weights[h] if weights else None
        total = total + F.cross_entropy(out, y, weight=w, ignore_index=data.IGNORE)
    return total


def _seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def _batches(rows, tokenizer, batch_size, max_len, device, shuffle=False, gen=None):
    order = torch.randperm(len(rows), generator=gen).tolist() if shuffle else range(len(rows))
    order = list(order)
    for i in range(0, len(order), batch_size):
        chunk = [rows[j] for j in order[i : i + batch_size]]
        enc = tokenizer(
            [r["text"] for r in chunk],
            padding=True,
            truncation=True,
            max_length=max_len,
            return_tensors="pt",
        )
        labels = [data.encode_labels(r) for r in chunk]
        y = {h: torch.tensor([lab[h] for lab in labels], device=device) for h in data.HEADS}
        yield enc["input_ids"].to(device), enc["attention_mask"].to(device), y


WEIGHT_POWER = {"balanced": 1.0, "sqrt": 0.5, "none": 0.0}


@torch.no_grad()
def predict_logits(net, tokenizer, rows, device=None, batch_size=16, max_len=256):
    """Raw logits per head as numpy arrays (rows x classes)."""
    device = device or _device()
    net.eval()
    out: dict[str, list] = {h: [] for h in data.HEADS}
    for ids, mask, _ in _batches(rows, tokenizer, batch_size, max_len, device):
        logits = net(ids, mask)
        for h in data.HEADS:
            out[h].append(logits[h].float().cpu().numpy())
    return {
        h: np.concatenate(v) if v else np.zeros((0, len(data.HEADS[h]))) for h, v in out.items()
    }


def predict(net, tokenizer, rows, device=None, batch_size=16, max_len=256) -> dict[str, list]:
    """Predicted class per head for each row (argmax)."""
    logits = predict_logits(net, tokenizer, rows, device, batch_size, max_len)
    return {h: [data.HEADS[h][i] for i in logits[h].argmax(-1)] for h in data.HEADS}


def _device() -> str:
    return "cuda" if torch.cuda.is_available() else "cpu"


def _score(rows, preds) -> dict[str, dict]:
    return {h: data.metrics([r["labels"].get(h) for r in rows], preds[h]) for h in data.HEADS}


def _mean_f1(scores) -> float:
    f1s = [s["macro_f1"] for s in scores.values() if s["macro_f1"] is not None]
    return sum(f1s) / len(f1s) if f1s else 0.0


def _vs(model_m, rules_m):
    a, b = model_m["macro_f1"], rules_m["macro_f1"]
    if a is None or b is None:
        return None
    return "better" if a > b + 1e-9 else "worse" if a < b - 1e-9 else "same"


def fit(
    train_rows: list[dict],
    es_rows: list[dict],
    tokenizer,
    encoder: nn.Module,
    *,
    epochs: int = 10,
    batch_size: int = 8,
    max_len: int = 256,
    lr: float = 5e-5,
    head_lr: float = 1e-3,
    weighting: str = "balanced",
    patience: int = 3,
    max_steps: int | None = None,
    seed: int = 0,
    device: str | None = None,
    fp16: bool = True,
    log=print,
):
    """Train on train_rows; keep the epoch with the best mean macro-F1 on es_rows.

    es_rows only pick the epoch (early stopping); report scores on other rows.
    Returns (net, info).
    """
    device = device or _device()
    _seed(seed)
    net = MultiHeadClassifier(encoder).to(device)
    power = WEIGHT_POWER[weighting]
    cw = {h: data.class_weights(train_rows, h, power=power) for h in data.HEADS}
    weights = (
        None if weighting == "none" else {h: torch.tensor(w, device=device) for h, w in cw.items()}
    )
    opt = torch.optim.AdamW(
        [
            {"params": net.encoder.parameters(), "lr": lr},
            {"params": net.heads.parameters(), "lr": head_lr},
        ],
        weight_decay=0.01,
    )
    use_amp = fp16 and device.startswith("cuda")
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    if device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats()
    gen = torch.Generator().manual_seed(seed)

    steps, best, best_state, best_epoch, bad, epoch = 0, -1.0, None, 0, 0, 0
    for epoch in range(1, epochs + 1):
        net.train()
        total = 0.0
        for ids, mask, y in _batches(
            train_rows, tokenizer, batch_size, max_len, device, shuffle=True, gen=gen
        ):
            with torch.autocast("cuda", dtype=torch.float16, enabled=use_amp):
                logits = net(ids, mask)
            loss = multi_head_loss(logits, y, weights)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            steps += 1
            total += loss.item()
            if max_steps and steps >= max_steps:
                break
        es_scores = _score(es_rows, predict(net, tokenizer, es_rows, device, max_len=max_len))
        score = _mean_f1(es_scores)
        log(f"epoch {epoch}: steps {steps}, loss {total:.3f}, early-stop mean macro-F1 {score:.3f}")
        if score > best:
            best, best_epoch, bad = score, epoch, 0
            best_state = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
        else:
            bad += 1
        if (max_steps and steps >= max_steps) or bad >= patience:
            break
    net.load_state_dict(best_state)
    peak = round(torch.cuda.max_memory_allocated() / 2**20) if device.startswith("cuda") else None
    info = {
        "epochs_run": epoch,
        "best_epoch": best_epoch,
        "steps": steps,
        "fp16": use_amp,
        "class_weights": cw,
        "peak_gpu_mb": peak,
    }
    return net, info


def temperatures(net, tokenizer, rows, device=None, max_len=256) -> dict[str, float]:
    """One temperature per head, fitted on rows (the early-stopping slice)."""
    from nr_train import calib

    logits = predict_logits(net, tokenizer, rows, device, max_len=max_len)
    y = {h: np.array([data.encode_labels(r)[h] for r in rows], dtype=int) for h in data.HEADS}
    return {h: calib.fit_temperature(logits[h], y[h]) for h in data.HEADS}


def train(
    rows: list[dict],
    tokenizer,
    encoder: nn.Module,
    out_dir: Path | str = DEFAULT_OUT,
    *,
    epochs: int = 10,
    batch_size: int = 8,
    max_len: int = 256,
    lr: float = 5e-5,
    head_lr: float = 1e-3,
    holdout: float = 0.2,
    class_weighting: bool = True,
    weighting: str | None = None,
    patience: int = 3,
    max_steps: int | None = None,
    seed: int = 0,
    device: str | None = None,
    fp16: bool = True,
    base: str = "",
    extra: dict | None = None,
    log=print,
) -> dict:
    """Fine-tune one model, save it with per-head temperatures, return the report.

    `holdout` rows are the early-stopping slice (they pick the epoch and the
    temperatures), so their scores are optimistic: report cross-validation
    scores (nr_train.cv) as the real numbers.
    """
    device = device or _device()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    weighting = weighting or ("balanced" if class_weighting else "none")
    train_rows, val_rows = data.split_holdout(rows, frac=holdout)
    net, info = fit(
        train_rows,
        val_rows,
        tokenizer,
        encoder,
        epochs=epochs,
        batch_size=batch_size,
        max_len=max_len,
        lr=lr,
        head_lr=head_lr,
        weighting=weighting,
        patience=patience,
        max_steps=max_steps,
        seed=seed,
        device=device,
        fp16=fp16,
        log=log,
    )
    model_scores = _score(val_rows, predict(net, tokenizer, val_rows, device, max_len=max_len))
    rules_scores = _score(val_rows, data.rules_predictions(val_rows))
    temps = temperatures(net, tokenizer, val_rows, device, max_len=max_len)
    report = {
        "base": base,
        "device": device,
        **info,
        "batch_size": batch_size,
        "max_len": max_len,
        "lr": lr,
        "seed": seed,
        "weighting": weighting,
        "class_weighting": weighting != "none",
        "train_rows": len(train_rows),
        "heldout_ids": [r["id"] for r in val_rows],
        "temperatures": temps,
        "heldout": {
            h: {
                "model": model_scores[h],
                "rules": rules_scores[h],
                "vs_rules": _vs(model_scores[h], rules_scores[h]),
            }
            for h in data.HEADS
        },
        **(extra or {}),
    }
    _save(net, tokenizer, out_dir, max_len, base, report, temps)
    return report


def _save(net, tokenizer, out_dir: Path, max_len: int, base: str, report: dict, temps) -> None:
    net.encoder.save_pretrained(out_dir / "encoder")
    tokenizer.save_pretrained(out_dir)
    heads = {k: v.contiguous() for k, v in net.heads.state_dict().items()}
    save_file(heads, str(out_dir / "heads.safetensors"))
    meta = {
        "heads": data.HEADS,
        "max_len": max_len,
        "pooling": "mean",
        "base": base,
        "temperatures": temps,  # divide logits by these before softmax
    }
    (out_dir / "heads.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out_dir / "metrics.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


def load(out_dir: Path | str, device: str | None = None):
    """(classifier, tokenizer) from a saved out_dir."""
    from transformers import AutoModel, AutoTokenizer

    out_dir = Path(out_dir)
    device = device or _device()
    encoder = AutoModel.from_pretrained(out_dir / "encoder")
    net = MultiHeadClassifier(encoder)
    net.heads.load_state_dict(load_file(str(out_dir / "heads.safetensors")))
    net = net.to(device).eval()
    return net, AutoTokenizer.from_pretrained(out_dir)
