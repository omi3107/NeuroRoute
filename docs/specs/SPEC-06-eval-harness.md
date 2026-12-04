# SPEC-06 — Eval harness (the proof)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [8], §4 C (D7, D13, D14, D20, D25, D27, D29)
> Depends on: SPEC-01. RAG metrics need SPEC-03.

## Problem Statement

The PS demands "measurable improvement over a fixed pipeline", and CLAUDE.md says every routing claim needs numbers. Without a fair, reliable eval, NeuroRoute is just a claim. Free-tier quotas make large benchmark runs fragile: one 429 halfway through can waste a whole run.

## Solution

- A **high-quality eval set** (~300 items: ~40% public benchmarks, ~60% own SpectoV-style, gold answers, strict train/test split) (D13).
- A **resumable, batched runner** that caches every response to disk and waits/retries on rate limits (D20).
- The same set run through **NeuroRoute** and **Fixed A** (always large), **Fixed B** (always small), **Fixed C** (RAG + large + verifier).
- **Metrics:** accuracy (exact match + rubric LLM judge), shadow cost, p50/p95 latency, escalation rate, RAG faithfulness / context precision.
- **Outputs:** cost-vs-accuracy chart, calibration plot, tuned thresholds (D14), offline routing table (D29), all saved for the Benchmarks page and README.

## User Stories

1. As a judge, I want a chart of cost vs accuracy for NeuroRoute and the fixed pipelines, so that I see the improvement at a glance.
2. As a judge, I want numbers on the test split only, so that results are honest.
3. As a judge, I want p50/p95 latency and escalation rate, so that I see speed and how often it escalates.
4. As a judge, I want a calibration plot, so that I can see whether "confidence 0.8" means ~80% right.
5. As the developer, I want eval items in a versioned file (id, app, input incl. optional file refs, gold answer, answer type, task, risk, split, source + licence), so that the set is reproducible.
6. As the developer, I want public items from GSM8K, MMLU slices and similar (licences recorded), so that part of the set is standard.
7. As the developer, I want own SpectoV-style items for the three apps (incl. RAG questions on the sample KB, high-risk ones, tool ones), so that the eval matches the product.
8. As the developer, I want a fixed, seeded train/test split stored in the file, so that tuning never touches test items.
9. As the developer, I want the runner to run in small batches with wait + retry on 429, so that free-tier limits don't kill the run (D20).
10. As the developer, I want every model response cached on disk keyed by (system, item, model, prompt hash), so that re-runs are free and a crashed run resumes.
11. As the developer, I want the runner to call the pipeline in-process (not over HTTP), so that runs are simple and fast.
12. As the developer, I want fixed baselines A/B/C built as forced plans through the same executor, so that the comparison is fair.
13. As the developer, I want exact-match scoring (normalised) for short answers and a rubric LLM judge for open answers, so that accuracy is meaningful.
14. As the developer, I want the judge model from a different family than the answer model where possible, so that the judge isn't grading itself.
15. As the developer, I want results stored in `eval_runs`/`eval_results` and exported as JSON/CSV, so that the UI and README read the same numbers.
16. As the developer, I want a threshold-tuning step on the train split that picks per-risk thresholds (and complexity cut-offs) maximising accuracy at lowest cost, written back to config, so that D14 is done from data.
17. As the developer, I want an offline routing table (task × complexity bucket → cheapest tier meeting the quality bar) built from train results, so that the planner's routing is "learned from our own benchmarks" (D29).
18. As the developer, I want a re-ranker on vs off comparison on Ragas-style context precision, so that D27 is checked.
19. As the developer, I want RAG faithfulness / answer relevance / context precision / recall computed for RAG items, so that RAG quality has numbers.
20. As the developer, I want a "dry run" mode with fake clients, so that the harness itself is tested without quota (D25).
21. As the developer, I want a summary report (markdown + chart PNGs/JSON) generated after a run, so that README and pitch get real numbers.
22. As the developer, I want a per-task breakdown (savings per task type), so that the pitch can say where routing helps most.

## Implementation Decisions

- **Location:** `eval/` area of the monorepo, importing the backend pipeline.
- **Eval set format:** JSONL with fields listed in story 5. Gold answers for every item. Licences recorded per source.
- **Size:** target ≈300 per D13. (REVIEW §5 suggests 100–150 if time is short; not decided — build the set in batches so any size works.)
- **Runner:** async, configurable batch size and concurrency, exponential back-off on `RateLimited`, disk cache (one JSON file per call or a SQLite file in `eval/` cache dir, gitignored), resumable by skipping cached results.
- **Systems:** `neuroroute` (normal pipeline), `fixed_a` (always large), `fixed_b` (always small), `fixed_c` (retrieve + large + verify). Fixed systems use the same executor with a forced plan and no controller escalation.
- **Scoring:** exact match after normalisation (numbers, case, punctuation); rubric judge (small JSON rubric, score 0/1 + reason) for open items.
- **Metrics:** accuracy, total and per-item shadow cost, p50/p95 ms, escalation rate, cache hit rate (if on), RAG metrics (Ragas-style, implemented with our own judge prompts or the Ragas library if light enough).
- **Tuning (D14):** grid search over thresholds per risk level and complexity cut-offs on train split; objective = minimise cost subject to accuracy ≥ Fixed A accuracy − small tolerance (configurable).
- **Calibration plot:** confidence buckets (e.g. 10) vs accuracy, on test split.
- **Charts:** matplotlib PNGs for README + JSON data for the frontend's Recharts.

## Testing Decisions

- Harness tests use fake clients only (D25): runner resumes from cache, retries on fake 429, fixed baselines produce forced plans, metrics maths (p50/p95, accuracy, calibration buckets) on small known data, split never leaks test items into tuning.
- Real benchmark runs are intentional, manual tickets — not pytest.
- **Prior art:** SPEC-01 per-stage tests.

## Out of Scope

- Online learning/bandits (D29).
- Human evaluation studies.

## Further Notes

- Start the real benchmark run early (REVIEW §5: quota). Fixed C may be dropped from a run if quota is tight — that is a run choice, not a design change; note it in the report if it happens.
- "Calibrated" may only be claimed after the plot supports it.

## Glossary

- **Eval set / gold answer:** test questions with known-correct answers.
- **Train/test split:** tune on one part, report on the other.
- **Fixed pipeline / baseline:** a simple always-the-same setup we compare against.
- **Exact match:** the answer equals the gold answer after cleanup.
- **Rubric LLM judge:** an LLM grades an answer against a short checklist.
- **p50 / p95:** the time 50% / 95% of requests finish within.
- **Calibration plot:** predicted confidence vs real accuracy per bucket.
- **Grid search:** try many setting combinations and keep the best.
