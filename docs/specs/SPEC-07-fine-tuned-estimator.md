# SPEC-07 — Fine-tuned estimator (ModernBERT multi-head)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [2] (D2, D23, §10b)
> Depends on: SPEC-01 (estimator interface), SPEC-06 (eval set, runner cache, split).

## Problem Statement

Rules miss subtle difficulty, and calling an LLM judge on every request costs ~200 ms and quota. The estimator must be fast (~20–40 ms) and cheap, or it wastes what it saves. Difficulty labels written by hand are guesses.

## Solution

Fine-tune **ModernBERT-base** on the local RTX 3060 (6 GB; Colab as backup) with several heads at once: difficulty, risk, needs_retrieval, needs_tool, domain/task (D2, D23). Labels for difficulty come from the **small-model labelling trick**: if the small model answers correctly → "easy", etc. Export to **ONNX** for fast CPU inference in the backend. Plug it into the estimator between rules and the LLM judge; its confidence decides whether the judge runs.

## User Stories

1. As the developer, I want a labelled training set built from public benchmarks + our own items (train split only), so that the classifier learns our task without touching test items.
2. As the developer, I want difficulty labels from running items through small/medium/large models and recording which tier first got it right, so that labels reflect real difficulty.
3. As the developer, I want the labelling run to reuse the SPEC-06 runner and disk cache, so that it costs as little quota as possible.
4. As the developer, I want risk / needs_retrieval / needs_tool / task labels from item metadata + rules + a few hand checks, so that all heads have data.
5. As the developer, I want a training script that fine-tunes ModernBERT-base with multiple heads on the local GPU within 6 GB (small batch, fp16, short max length), so that training runs on my laptop (D23).
6. As the developer, I want a Colab notebook path as backup, so that a GPU problem doesn't block me.
7. As the developer, I want held-out metrics per head (accuracy/F1) printed and saved, so that I know the classifier is better than rules.
8. As the developer, I want the model exported to ONNX (optionally int8-quantised) and loaded with onnxruntime on CPU, so that it fits HF Spaces RAM and runs ~20–40 ms (§10b).
9. As the developer, I want `complexity_score = 0·p(easy) + 0.5·p(medium) + 1·p(hard)` and `estimator_confidence` from the head probabilities, so that the planner routes on a score (D29).
10. As the developer, I want the classifier as a layer behind the existing estimator interface, so that the planner doesn't change.
11. As the developer, I want rules to still override hard signals (image → vision, "today" → clock), so that obvious cases stay correct.
12. As the developer, I want the LLM judge called only when classifier confidence is below a cut-off, so that judge calls become rare.
13. As the developer, I want a config flag to turn the classifier on/off, so that I can compare and fall back if the model file is missing.
14. As the developer, I want the estimator to fall back to rules + judge if the ONNX file fails to load, with a startup warning, so that the gateway never breaks.
15. As a judge, I want a small table comparing rules-only vs rules+classifier (estimator accuracy, judge-call rate, routing cost), so that the fine-tune's value is shown with numbers.
16. As the developer, I want model weights kept out of Git (gitignored) and baked into the Docker image (SPEC-09) or downloaded from HF Hub, so that the repo stays small. *(Changed by D80/D81: the served ONNX estimator ships via Git LFS and is copied into the image; training checkpoints stay gitignored.)*

## Implementation Decisions

- **Location:** `training/` (data build, train, export scripts); inference wrapper in backend estimator.
- **Model:** `answerdotai/ModernBERT-base` (D23); DeBERTa-v3-small allowed as fallback if ModernBERT has issues — note in decision log if used.
- **Heads:** difficulty (3 classes), risk (2), needs_retrieval (2), needs_tool (4: none/calculator/web_search/clock), task (classes from Task Profile).
- **Training:** Hugging Face Transformers + PyTorch with CUDA; fp16; max length ~256; weighted loss sum; early stopping on held-out part of the train split.
- **Export:** ONNX via optimum/torch.onnx; onnxruntime CPU in backend; tokenizer files shipped with the model.
- **Hosting of weights:** HF Hub model repo (public, disclosed) or baked into image; not in Git.
- **Training environment:** separate uv dependency group/extra so the backend image doesn't pull PyTorch.

## Testing Decisions

- Backend tests use a fake classifier (scripted probabilities) behind the estimator interface: high confidence → no judge; low confidence → judge called; missing model file → rules fallback.
- Unit test for complexity score maths.
- Training scripts are verified by a tiny smoke run (few steps on a few items), not full training in pytest.
- **Prior art:** SPEC-01 estimator tests.

## Out of Scope

- Online/continuous retraining. Classifiers for non-text inputs (rules handle modality flags).

## Further Notes

- REVIEW §5 rates this L+ and suggests a fallback (logistic regression on Gemini embeddings). D17 + D23 stand; this is a power-up ticket set built after core + eval + UI.

## Glossary

- **Fine-tuning:** extra training of a pre-trained model on our own task.
- **ModernBERT:** a small, fast text-understanding model, good for classification.
- **Head:** one output of a classifier (e.g. difficulty).
- **fp16:** half-precision numbers; uses less GPU memory.
- **F1:** a score combining precision and recall.
- **Quantisation (int8):** storing weights with fewer bits so the model is smaller and faster.
