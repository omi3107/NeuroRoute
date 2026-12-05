# Eval set (T-06.01)

`data/eval_set_v1.jsonl`: 300 items (97 in T-06.01, grown in T-06.06), one JSON object per line. Built by `scripts/build_eval_set.py` (public rows fetched verbatim + `data/own_items_v1.jsonl` + `own_items_v2.jsonl`; images drawn by `scripts/make_images.py` into `data/files/`). Validate from `backend/`: `uv run python -m neuroroute.evalset`.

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
`split = test` if `sha256("neuroroute-eval-v1:" + id)` (first 8 bytes / 2^64) < 0.4, else `train`. Depends only on the id: re-running or adding items never moves an item; the validator rejects any split that differs from the formula (no hand-moved test items). Now: train 175, test 125 (the first 97 items kept their ids and splits). Tuning (06.07, 06.08) and SPEC-07 use train only; reported numbers use test only.

## Sources and licences
| Source | Items | Rows | Licence |
|---|---|---|---|
| GSM8K (`openai/gsm8k`, main, test) | 60 | rows 0-59 | MIT |
| MMLU (`cais/mmlu`, test) | 60 | high_school_computer_science 0-6, high_school_biology 0-6, college_medicine 0-5, high_school_mathematics 0-14, clinical_knowledge 0-14, computer_security 0-9 | MIT |
| Own (written for NeuroRoute, answers from `backend/kb/`, see `backend/kb/SOURCES.md`; a few general-knowledge items) | 180 | 60 per app | CC BY 4.0 |
| Own images (`data/files/*.png`, drawn with Pillow; fictional labels/screens) | 8 files, 11 items | - | CC BY 4.0 |

## Report (T-06.04)

`uv run python -m neuroroute.evalreport ../eval/results/<run>.json` (from `backend/`) writes `<run>-report/`: report.md, report.json (UI chart data), cost_vs_accuracy.png, calibration.png. Calibration uses neuroroute's test-split answers, 10 buckets, ECE (expected calibration error = average gap between confidence and real accuracy). Confidence is not calibrated until validated (≥30 items, ECE ≤ 0.10).

## Known gaps (v1)
- Mix now: 40% public / 60% own; 102 RAG, 89 tool, 37 high-risk, 16 document, 11 image items.
- No audio items yet (no recorded test clips).
- No clock / web-search items: their gold answers change over time.
- No `code` task items (code input dropped, D54; validator rejects them).

# Runner (T-06.02)
From `backend/`:
- Dry run (fake models, no DB, no quota): `uv run python -m neuroroute.evalrun --dry-run --limit 5`
- Real run: `uv run python -m neuroroute.evalrun --split test --name run1` (options: `--systems neuroroute,fixed_a,fixed_b`, `--limit`, `--batch 5`, `--concurrency 2`, `--no-db`)

| System | What it does |
|---|---|
| `neuroroute` | full pipeline (estimator, planner, checks, escalation) |
| `fixed_a` | always the large model: one forced plan (doc_read/vision only if the input needs it → generate), no estimator, no check, no escalation, no tools, no retrieval |
| `fixed_b` | same, always the small model |

- **Cache:** `eval/cache/<system>/<item>-<models hash>-<prompt hash>.json` (gitignored). Kill and re-run: cached items are skipped. Only successful answers are cached.
- **Rate limits:** a 429 waits 5, 10, 20, 40, 80 s (cap 120 s), then the item is marked an error (not cached, retried next run).
- **Scoring:** exact match. number = last number in the answer; choice = the picked letter A-D (two letters = wrong); short = normalised gold appears in the answer. `open` items are unscored until the rubric judge (T-06.03).
- **Outputs:** `eval/results/<name>.json` + `.csv`, and rows in `eval_runs` / `eval_results` when the DB is up. Semantic cache is off during runs.

# Judge + metrics (T-06.03)
- **Rubric judge** (`neuroroute.evaljudge`): grades `open` items only. Judge = strongest general model from a **different family** than the model that answered (so Fixed A's gpt-oss answers are graded by Gemini, and Gemini answers by gpt-oss). Reply must be JSON `{"score": 0|1, "reason": ...}`. Verdicts are cached in `eval/cache/judge/`. Judge cost is eval overhead, not added to the system's cost. Bad JSON or a provider error leaves the item unscored (`details.judge_error`); 429 retries like answers. `--no-judge` skips it.
- **Metrics** (`neuroroute.evalmetrics`), per system and per task: accuracy (scored items only), total cost and cost per item, p50/p95 latency (linear interpolation; error rows left out), escalation rate (share of items with ≥1 re-plan), errors, and savings vs each baseline (`saving_pct` = (baseline cost − NeuroRoute cost) / baseline cost × 100, `accuracy_delta`). All saved under `report` in the results JSON.
