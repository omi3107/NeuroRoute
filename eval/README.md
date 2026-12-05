# Eval set (T-06.01)

`data/eval_set_v1.jsonl`: 97 items, one JSON object per line. Built by `scripts/build_eval_set.py` (public rows fetched verbatim + `data/own_items_v1.jsonl`). Validate from `backend/`: `uv run python -m neuroroute.evalset`.

## Fields
| Field | Meaning |
|---|---|
| `id` | unique, e.g. `gsm8k-001`, `mmlu-007`, `own-sup-003` |
| `app_id` | gateway app that "asks" (a label, must exist in config) |
| `input` | same as `/v1/infer`: `text`, optional `document` / `image` / `audio` = path from repo root |
| `gold` | correct answer. `number` / `choice` (A-D) / `short` → exact match; `open` → key points for the rubric judge |
| `answer_type` | `number`, `choice`, `short`, `open` |
| `task`, `risk`, `needs_tool`, `needs_retrieval` | expected Task Profile labels (pipeline literals) |
| `split` | `train` or `test` (see below) |
| `source`, `licence`, `source_ref` | where the item/gold comes from (dataset row or KB file section) |

## Split (fixed, seeded)
`split = test` if `sha256("neuroroute-eval-v1:" + id)` (first 8 bytes / 2^64) < 0.4, else `train`. Depends only on the id: re-running or adding items never moves an item; the validator rejects any split that differs from the formula (no hand-moved test items). v1: train 55, test 42. Tuning (06.07, 06.08) and SPEC-07 use train only; reported numbers use test only.

## Sources and licences
| Source | Items | Rows | Licence |
|---|---|---|---|
| GSM8K (`openai/gsm8k`, main, test) | 20 | rows 0-19 | MIT |
| MMLU (`cais/mmlu`, test) | 20 | high_school_computer_science 0-6, high_school_biology 0-6, college_medicine 0-5 | MIT |
| Own (written for NeuroRoute, answers from `backend/kb/`, see `backend/kb/SOURCES.md`) | 57 | 19 per app | CC BY 4.0 |

## Known gaps (v1)
- No image or audio items yet (no test files); added in T-06.06.
- No clock / web-search items: their gold answers change over time.
- No `code` task items (code input dropped, D54; validator rejects them).
- Mix: 10 high-risk items (5 in test); tasks mostly qa/calc.
