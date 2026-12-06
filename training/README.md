# training/ — fine-tuned estimator (SPEC-07)

Separate uv project so the backend image never pulls PyTorch. It depends on
`../backend` (editable) for the label vocab and the rules baseline.

| Step | Ticket | Command / file |
|---|---|---|
| Labels | T-07.01 | `backend: uv run python -m neuroroute.labels` → `data/labels_v1.jsonl` |
| Fine-tune | T-07.02 | `uv run python -m nr_train.train` → `models/estimator_v1/` (gitignored) |
| CV + v2 model | D74 | `uv run python -m nr_train.cv` → `results/cv_v2.json`, `models/estimator_v2/` |
| CV + v4 model | D77 | `uv run python -m nr_train.cv --results results/cv_v4.json --final-out models/estimator_v4` |
| ONNX | T-07.03 | `uv run python -m nr_train.export` → `backend/models/estimator/` (Git LFS, D81) |

## Fine-tune (local, RTX 3060 6 GB)

```powershell
cd training
uv sync                                   # torch CUDA 12.6 wheels, transformers
uv run python -m nr_train.train --max-steps 5   # smoke run
uv run python -m nr_train.train                 # full run
uv run pytest                             # tiny random model on CPU, no download
```

- Model: `answerdotai/ModernBERT-base`, mean pooling, one linear head each for
  difficulty / risk / needs_retrieval / needs_tool / task.
- Loss: sum of per-head cross-entropy with balanced class weights (88% of
  rows are "easy"); unknown labels are masked. `--no-class-weights` turns them off.
- fp16 on CUDA, batch 8, max length 256, AdamW (encoder 5e-5, heads 1e-3).
- Held-out: 20% of the train split, stratified by difficulty, picked by id hash
  (deterministic). Early stopping (patience 3) on mean held-out macro-F1.
- Output: `encoder/`, tokenizer files, `heads.safetensors`, `heads.json`
  (head order + classes), `metrics.json` (per-head accuracy / macro-F1 for the
  model and the rules layer on the same held-out rows, peak GPU MB).

## Colab backup

If the local GPU fails, run the same code on a free Colab T4 (16 GB):

```python
!git clone <your repo url> NeuroRoute
%cd NeuroRoute/training
!pip install -q uv && uv sync
!uv run python -m nr_train.train
# download the result
!cd models && zip -qr estimator_v1.zip estimator_v1
from google.colab import files; files.download("models/estimator_v1.zip")
```

Unzip into `training/models/` locally. Weights never go into Git.
