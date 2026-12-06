"""Cross-validated evaluation for the estimator (T-07.02 v2).

Stratified k-fold: every row is tested once. Inside each training fold a
separate early-stopping slice picks the epoch and fits the temperatures, so
test rows never influence training. Several seeds, mean +/- spread.

From training/:
    uv run python -m nr_train.cv                 # rules + old config + sweep + final model
    uv run python -m nr_train.cv --quick         # 1 seed, no sweep (smoke)
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

import numpy as np

from nr_train import calib, data, model

REPO = Path(__file__).resolve().parents[3]
DEFAULT_DATA = [
    REPO / "training/data/labels_v1.jsonl",
    REPO / "training/data/labels_extra_v1.jsonl",
    REPO / "training/data/labels_extra_v2.jsonl",  # D75: more medium/hard rows
]
DEFAULT_RESULTS = REPO / "training/results/cv_v3.json"

# The D73 run's settings ("old run"), re-run on the same folds.
OLD = {"lr": 5e-5, "weighting": "balanced", "epochs": 10, "patience": 3}
GRID_LR = [2e-5, 5e-5, 1e-4]
GRID_WEIGHTING = ["balanced", "sqrt", "none"]
FIT_KEYS = {
    "lr",
    "head_lr",
    "weighting",
    "epochs",
    "patience",
    "max_steps",
    "max_len",
    "batch_size",
}


def _truth(rows, head):
    return [r["labels"].get(head) for r in rows]


def _std(xs):
    return statistics.pstdev(xs) if len(xs) > 1 else 0.0


def cross_validate(
    rows,
    tokenizer,
    make_encoder,
    cfg,
    *,
    k=5,
    seeds=(0,),
    es_frac=0.15,
    device=None,
    on_fold=None,
    log=print,
) -> dict:
    """Out-of-fold predictions and a per-head summary for one config."""
    folds = data.stratified_kfold(rows, k=k)
    pos = {r["id"]: i for i, r in enumerate(rows)}
    fit_cfg = {key: v for key, v in cfg.items() if key in FIT_KEYS}
    oof, per_fold = [], {h: [] for h in data.HEADS}
    probs = []  # per seed: calibrated difficulty probabilities, row order
    pooled = {h: [] for h in data.HEADS}
    ece_raw, ece_cal = {h: [] for h in data.HEADS}, {h: [] for h in data.HEADS}
    for seed in seeds:
        logits = {h: np.zeros((len(rows), len(c))) for h, c in data.HEADS.items()}
        temps_at = {h: np.ones(len(rows)) for h in data.HEADS}
        for f, (train_part, test) in enumerate(folds):
            tr, es = data.split_holdout(train_part, frac=es_frac)
            net, info = model.fit(
                tr,
                es,
                tokenizer,
                make_encoder(),
                seed=seed,
                device=device,
                log=lambda m: None,
                **fit_cfg,
            )
            temps = model.temperatures(
                net, tokenizer, es, device, max_len=fit_cfg.get("max_len", 256)
            )
            out = model.predict_logits(
                net, tokenizer, test, device, max_len=fit_cfg.get("max_len", 256)
            )
            idx = [pos[r["id"]] for r in test]
            for h in data.HEADS:
                logits[h][idx] = out[h]
                temps_at[h][idx] = temps[h]
                preds = [data.HEADS[h][i] for i in out[h].argmax(-1)]
                m = data.metrics(_truth(test, h), preds)
                if m["macro_f1"] is not None:
                    per_fold[h].append(m)
            if on_fold:
                on_fold(
                    {
                        "seed": seed,
                        "fold": f,
                        "best_epoch": info["best_epoch"],
                        "train_ids": [r["id"] for r in tr],
                        "es_ids": [r["id"] for r in es],
                        "test_ids": [r["id"] for r in test],
                        "peak_gpu_mb": info["peak_gpu_mb"],
                    }
                )
            log(f"  seed {seed} fold {f}: best epoch {info['best_epoch']}")
            del net
            _free(device)
        preds = {h: [data.HEADS[h][i] for i in logits[h].argmax(-1)] for h in data.HEADS}
        oof.append(preds)
        d = logits["difficulty"] / temps_at["difficulty"][:, None]
        probs.append(calib.softmax(d))
        for h in data.HEADS:
            pooled[h].append(data.metrics(_truth(rows, h), preds[h]))
            y = np.array([data.encode_labels(r)[h] for r in rows])
            ece_raw[h].append(calib.ece(calib.softmax(logits[h]), y))
            ece_cal[h].append(calib.ece(calib.softmax(logits[h] / temps_at[h][:, None]), y))
    summary = {}
    for h in data.HEADS:
        summary[h] = {
            "n": pooled[h][0]["n"],
            "accuracy": statistics.mean(m["accuracy"] for m in pooled[h]),
            "macro_f1": statistics.mean(m["macro_f1"] for m in pooled[h]),
            "macro_f1_std": _std([m["macro_f1"] for m in per_fold[h]]),
            "accuracy_std": _std([m["accuracy"] for m in per_fold[h]]),
            "ece_raw": statistics.mean(ece_raw[h]),
            "ece_calibrated": statistics.mean(ece_cal[h]),
        }
    classes = data.HEADS["difficulty"]
    truth = _truth(rows, "difficulty")
    pcf = [data.per_class_f1(truth, p["difficulty"], classes) for p in oof]
    conf = np.sum([data.confusion(truth, p["difficulty"], classes) for p in oof], axis=0)
    return {
        "config": cfg,
        "k": k,
        "seeds": list(seeds),
        "summary": summary,
        "difficulty_detail": {
            "per_class_f1": {c: statistics.mean(d[c] for d in pcf) for c in classes},
            "confusion": conf.tolist(),
            "confusion_note": f"rows = truth, columns = predicted; sum of {len(seeds)} seed(s)",
        },
        "oof": oof,
        "oof_difficulty_probs": probs,
    }


def oof_scores(rows, probs) -> dict:
    """id -> out-of-fold calibrated p(easy/medium/hard) and complexity score.

    Score = 0*p(easy) + 0.5*p(medium) + 1*p(hard), as the shipped classifier."""
    classes = data.HEADS["difficulty"]
    mean = np.mean(probs, axis=0)
    out = {}
    for r, p in zip(rows, mean, strict=True):
        pd = {c: float(x) for c, x in zip(classes, p, strict=True)}
        score = 0.5 * pd.get("medium", 0.0) + pd.get("hard", 0.0)
        out[r["id"]] = {"probs": pd, "score": round(score, 4)}
    return out


def _free(device):
    import torch

    if (device or model._device()).startswith("cuda"):
        torch.cuda.empty_cache()


def rules_cv(rows, folds) -> dict:
    """Rules-only baseline scored on the same folds."""
    preds = data.rules_predictions(rows)
    pos = {r["id"]: i for i, r in enumerate(rows)}
    summary = {}
    for h in data.HEADS:
        fold_m = []
        for _, test in folds:
            p = [preds[h][pos[r["id"]]] for r in test]
            m = data.metrics(_truth(test, h), p)
            if m["macro_f1"] is not None:
                fold_m.append(m)
        m = data.metrics(_truth(rows, h), preds[h])
        summary[h] = {
            **m,
            "macro_f1_std": _std([x["macro_f1"] for x in fold_m]),
            "accuracy_std": _std([x["accuracy"] for x in fold_m]),
            "n_folds": len(fold_m),
        }
    classes = data.HEADS["difficulty"]
    truth = _truth(rows, "difficulty")
    return {
        "summary": summary,
        "difficulty_detail": {
            "per_class_f1": data.per_class_f1(truth, preds["difficulty"], classes),
            "confusion": data.confusion(truth, preds["difficulty"], classes),
        },
    }


def comparison(*, new, old, rules) -> dict:
    """Per head: accuracy, macro-F1 (+ spread) for new config, old config, rules."""
    keys = ("accuracy", "macro_f1", "macro_f1_std")
    return {
        h: {
            name: {key: src[h].get(key) for key in keys}
            for name, src in (("new", new), ("old", old), ("rules", rules))
        }
        for h in data.HEADS
    }


def _mean_f1(summary) -> float:
    return statistics.mean(s["macro_f1"] for s in summary.values())


def _key(cfg) -> str:
    return json.dumps(cfg, sort_keys=True)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", type=Path, nargs="+", default=DEFAULT_DATA)
    p.add_argument("--base", default="answerdotai/ModernBERT-base")
    p.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    p.add_argument("--final-out", type=Path, default=REPO / "training/models/estimator_v3")
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    p.add_argument("--quick", action="store_true", help="1 seed, no sweep, no final model")
    p.add_argument("--device", default=None)
    p.add_argument(
        "--oof-out",
        type=Path,
        default=None,
        help="only write out-of-fold difficulty scores (best config, given seeds) here",
    )
    a = p.parse_args(argv)

    from transformers import AutoModel, AutoTokenizer

    rows = data.load_rows(a.data)
    tokenizer = AutoTokenizer.from_pretrained(a.base)
    make_encoder = lambda: AutoModel.from_pretrained(a.base)  # noqa: E731
    seeds = a.seeds[:1] if a.quick else a.seeds
    a.results.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(a.results.read_text()) if a.results.exists() else {}
    names = [p.name for p in a.data]
    if state.get("data") != names or state.get("rows") != len(rows):
        state = {"data": names, "rows": len(rows), "runs": {}}

    def run(cfg, seeds_):
        key = _key(cfg) + f"|{seeds_}"
        if key not in state["runs"]:
            print(f"CV {cfg} seeds {seeds_}", flush=True)
            res = cross_validate(
                rows, tokenizer, make_encoder, cfg, k=a.k, seeds=seeds_, device=a.device
            )
            res.pop("oof")
            state["runs"][key] = res
            a.results.write_text(json.dumps(state, indent=1), encoding="utf-8")
        return state["runs"][key]

    if a.oof_out:  # T-06.07 v3: honest scores for cut-off tuning
        cfg = state.get("best_config") or OLD
        print(f"OOF {cfg} seeds {seeds}", flush=True)
        res = cross_validate(
            rows, tokenizer, make_encoder, cfg, k=a.k, seeds=seeds, device=a.device
        )
        a.oof_out.parent.mkdir(parents=True, exist_ok=True)
        out = {"config": cfg, "k": a.k, "seeds": list(seeds), "data": names}
        out["summary"] = res["summary"]["difficulty"]
        out["scores"] = oof_scores(rows, res["oof_difficulty_probs"])
        a.oof_out.write_text(json.dumps(out, indent=1), encoding="utf-8")
        print(f"wrote {a.oof_out}", flush=True)
        return 0

    folds = data.stratified_kfold(rows, k=a.k)
    rules = rules_cv(rows, folds)
    old = run(OLD, seeds)
    best_cfg = OLD
    if not a.quick:
        sweep = {}
        for lr in GRID_LR:
            for w in GRID_WEIGHTING:
                cfg = {**OLD, "lr": lr, "weighting": w}
                sweep[_key(cfg)] = _mean_f1(run(cfg, seeds[:1])["summary"])
        best_cfg = json.loads(max(sweep, key=sweep.get))
        state["sweep_seed0_mean_macro_f1"] = sweep
    new = run(best_cfg, seeds)
    table = comparison(new=new["summary"], old=old["summary"], rules=rules["summary"])
    state.update(
        {
            "best_config": best_cfg,
            "old_config": OLD,
            "rules": rules,
            "comparison": table,
            "difficulty_detail": {
                "new": new["difficulty_detail"],
                "old": old["difficulty_detail"],
                "rules": rules["difficulty_detail"],
            },
            "calibration": {
                h: {k: new["summary"][h][k] for k in ("ece_raw", "ece_calibrated")}
                for h in data.HEADS
            },
        }
    )
    a.results.write_text(json.dumps(state, indent=1), encoding="utf-8")
    for h, row in table.items():
        print(h, {n: round(v["macro_f1"], 3) for n, v in row.items()})
    if not a.quick:
        model.train(
            rows,
            tokenizer,
            make_encoder(),
            a.final_out,
            seed=seeds[0],
            base=a.base,
            holdout=0.15,
            device=a.device,
            **{k: v for k, v in best_cfg.items() if k in FIT_KEYS},
            extra={
                "cv": {
                    "comparison": table,
                    "best_config": best_cfg,
                    "k": a.k,
                    "seeds": seeds,
                    "data": names,
                }
            },
        )
        print(f"final model saved to {a.final_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
