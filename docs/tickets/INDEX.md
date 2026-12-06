# Tickets — INDEX (build order)

Generated 4 Dec 2026 from `docs/specs/`. Source of truth for status: this table (`todo` / `doing` / `done`).

- **57 tickets:** 28 core (~63 h), 29 power-up (~66 h).
- **Core** = needed for a submittable demo. **Power-up** = full scope (D17 stands); order only.
- **⭐ = critical path** (longest blocker chain to a shipped demo).
- **Soft link** = use the other ticket's output if it's done, never wait for it.
- **Work the frontier:** pick the first `todo` row whose blockers are all `done`.
- Every ticket ends with one local commit naming its ID; no push unless the user says (D24).

## Critical path
00.01 → 00.02 → 00.03 → 01.01 → 01.03 → 01.04 → 01.05 → 01.06 → 06.02 → 06.03 → 06.04 → 08.06 → 09.02 → 09.03 → 09.04

~34.5 h of hard-blocked work in a row. Core branches that run beside it and join it: 00.04 → 00.05 (DB + early deploy; joins at 01.01, 08.01, 09.01); 01.02 (normalizer); 01.08 → 08.01 → 08.02–08.05 (UI; 08.01 joins at 08.06); 06.01 (joins at 06.02); 06.05 (joins at 09.03); 09.01 (joins at 09.02); 09.05 (after 09.02 + 09.03).

## Risk note
Core alone is ~63 h of work against ~2 days left (REVIEW-01-vs-02 §5). Keep the core rows moving first; power-ups only once core is green and deployed. Start benchmark run #1 (06.05) early because of free-tier quotas.

## Build order
| # | Ticket | Type | Blocked by | Effort | Status |
|---|---|---|---|---|---|
| 1 | [T-00.01](SPEC-00/T-00.01-repo-bootstrap-health.md) Repo bootstrap + health check ⭐ | core | — | 1.5 h | done |
| 2 | [T-00.02](SPEC-00/T-00.02-config-yaml-shadow-cost.md) Config YAML + shadow cost ⭐ | core | 00.01 | 1.5 h | done |
| 3 | [T-00.03](SPEC-00/T-00.03-modelclient-registry-fakes.md) ModelClient + provider registry + fake clients ⭐ | core | 00.02 | 2.5 h | done |
| 4 | [T-00.04](SPEC-00/T-00.04-postgres-pgvector-schema.md) Postgres + pgvector schema | core | 00.01 | 2 h | done |
| 5 | [T-00.05](SPEC-00/T-00.05-early-minimal-deploy.md) Early minimal deploy (Render + Neon + Vercel hello) | core | 00.04 | 2.5 h | done |
| 6 | [T-01.01](SPEC-01/T-01.01-tracer-bullet-infer.md) Tracer bullet: text through `/v1/infer` ⭐ | core | 00.03, 00.04 | 3 h | done |
| 7 | [T-01.02](SPEC-01/T-01.02-text-normalizer.md) Full text normalizer | core | 01.01 | 1.5 h | done |
| 8 | [T-01.03](SPEC-01/T-01.03-rules-estimator-task-profile.md) Rules estimator → full Task Profile ⭐ | core | 01.01 | 2.5 h | done |
| 9 | [T-01.04](SPEC-01/T-01.04-planner-tiers-budget.md) Planner: tiers, Auto budget, reasons ⭐ | core | 01.03 | 2 h | done |
| 10 | [T-01.05](SPEC-01/T-01.05-confidence-check-verify.md) Confidence check + verify node ⭐ | core | 01.04 | 2.5 h | done |
| 11 | [T-01.06](SPEC-01/T-01.06-controller-replan.md) Controller: targeted re-plan + ladder + budget stop ⭐ | core | 01.05 | 2.5 h | done |
| 12 | [T-01.08](SPEC-01/T-01.08-sse-stream-endpoint.md) SSE stream endpoint | core | 01.06 | 2 h | done |
| 13 | [T-06.01](SPEC-06/T-06.01-eval-set-first-100.md) Eval set format + first ~100 items | core | 01.01 | 2.5 h | done |
| 14 | [T-06.02](SPEC-06/T-06.02-eval-runner-fixed-ab.md) Eval runner + Fixed A/B + exact match ⭐ | core | 06.01, 01.06 | 3 h | done |
| 15 | [T-06.03](SPEC-06/T-06.03-rubric-judge-breakdown.md) Rubric LLM judge + per-task breakdown ⭐ | core | 06.02 | 2 h | done |
| 16 | [T-06.04](SPEC-06/T-06.04-eval-report-charts.md) Eval report: cost-vs-accuracy + calibration plot ⭐ | core | 06.03 | 2 h | done |
| 17 | [T-06.05](SPEC-06/T-06.05-benchmark-run-1.md) Real benchmark run #1 | core | 06.04 | 2.5 h | done |
| 18 | [T-08.01](SPEC-08/T-08.01-ui-shell-streaming-chat.md) Three-panel shell + streaming chat + event reducer | core | 00.05, 01.08 | 3 h | done |
| 19 | [T-08.02](SPEC-08/T-08.02-how-it-thought-strip.md) "How NeuroRoute thought" strip + confidence badge | core | 08.01 | 2 h | done |
| 20 | [T-08.03](SPEC-08/T-08.03-live-plan-graph.md) Live React Flow plan graph | core | 08.01 | 3 h | done |
| 21 | [T-08.04](SPEC-08/T-08.04-live-metrics-panel.md) Live metrics panel | core | 08.01 | 1.5 h | done |
| 22 | [T-08.05](SPEC-08/T-08.05-app-switcher-chips-budget.md) App switcher + prompt chips + budget settings | core | 08.01 | 2 h | done |
| 23 | [T-08.06](SPEC-08/T-08.06-benchmarks-page.md) Benchmarks page ⭐ | core | 08.01, 06.04 | 2 h | done |
| 24 | [T-09.01](SPEC-09/T-09.01-production-docker-image.md) Production Docker image | core | 00.05 (soft: 03.03, 07.03) | 2 h | done |
| 25 | [T-09.02](SPEC-09/T-09.02-final-deploy-warmup.md) Final deploy + warm-up + smoke check ⭐ | core | 09.01, 08.06 | 2.5 h | todo |
| 26 | [T-09.03](SPEC-09/T-09.03-readme-mermaid-disclosures.md) README + Mermaid diagrams + disclosures ⭐ | core | 06.05, 09.02 | 3 h | todo |
| 27 | [T-05.04](SPEC-05/T-05.04-provider-fallback-chain.md) Provider fallback chain | power-up | 01.06 | 2 h | done |
| 28 | [T-01.07](SPEC-01/T-01.07-llm-judge-when-unsure.md) LLM judge when the estimator is unsure | power-up | 01.03 | 1.5 h | done |
| 29 | [T-02.01](SPEC-02/T-02.01-calculator-tool-agreement.md) Calculator tool + tool agreement | power-up | 01.06 | 2.5 h | done |
| 30 | [T-02.02](SPEC-02/T-02.02-web-search-clock.md) Web search (Tavily) + clock | power-up | 02.01 | 2.5 h | done |
| 31 | [T-05.01](SPEC-05/T-05.01-app-profiles-applied.md) App profiles applied | power-up | 01.06 | 2 h | done |
| 32 | [T-03.01](SPEC-03/T-03.01-ingestion-basic.md) RAG ingestion (basic) | power-up | 00.03, 00.04 | 3 h | done |
| 33 | [T-03.07](SPEC-03/T-03.07-sample-knowledge-base.md) Sample knowledge base for 3 apps | power-up | 03.01 | 2.5 h | done |
| 34 | [T-03.02](SPEC-03/T-03.02-retrieve-hybrid-rrf-citations.md) Retrieve node: hybrid search + RRF + citations | power-up | 03.01, 01.06 | 2.5 h | done |
| 35 | [T-03.03](SPEC-03/T-03.03-reranker-onnx-hf.md) Re-ranker: local ONNX MiniLM + HF API main | power-up | 03.02 | 2.5 h | done |
| 36 | [T-03.04](SPEC-03/T-03.04-grounding-redo-retrieval.md) Grounding signal + "redo retrieval" re-plan | power-up | 03.02 | 2.5 h | done |
| 37 | [T-03.05](SPEC-03/T-03.05-corrective-rag.md) Corrective check (CRAG) | power-up | 03.04 (soft: 02.02) | 2 h | done |
| 38 | [T-03.06](SPEC-03/T-03.06-contextual-chunk-notes.md) Contextual chunk notes | power-up | 03.01 | 1.5 h | done |
| 39 | [T-04.01](SPEC-04/T-04.01-image-input-vision-node.md) Normalizer dispatcher + image input + vision node | power-up | 01.06 | 3 h | done |
| 40 | [T-05.03](SPEC-05/T-05.03-input-limits-per-type.md) Input limits per type | power-up | 04.01 | 1 h | done |
| 41 | [T-04.02](SPEC-04/T-04.02-document-upload-doc-read.md) Document upload → doc_read | power-up | 04.01, 03.02 | 2.5 h | done |
| 42 | [T-04.03](SPEC-04/T-04.03-scanned-pdf-vision.md) Scanned PDF via vision | power-up | 04.02 | 1.5 h | done |
| 43 | [T-04.04](SPEC-04/T-04.04-audio-whisper.md) Audio input via Groq Whisper | power-up | 04.01 | 2 h | done |
| 44 | T-04.05 Code input (read only): dropped (user, 5 Dec; D54), ticket file removed | power-up | 04.01 | - | dropped |
| 45 | [T-08.07](SPEC-08/T-08.07-uploads-citations-ui.md) Uploads + clickable citations | power-up | 08.02, 04.01 | 2.5 h | done |
| 46 | [T-05.02](SPEC-05/T-05.02-api-keys-rate-limits.md) Per-app API keys + rate limits | power-up | 05.01, 08.05 | 2.5 h | done |
| 47 | [T-05.05](SPEC-05/T-05.05-semantic-cache.md) Semantic cache | power-up | 03.01, 05.01 | 2.5 h | done |
| 48 | [T-06.06](SPEC-06/T-06.06-eval-set-300.md) Grow eval set to ~300 | power-up | 06.01 (soft: 03.07) | 3 h | done |
| 49 | [T-06.07](SPEC-06/T-06.07-threshold-tuning.md) Threshold tuning on train split | power-up | 06.05 | 2 h | done |
| 50 | [T-06.08](SPEC-06/T-06.08-offline-routing-table.md) Offline routing table | power-up | 06.07 | 2 h | todo |
| 51 | [T-06.09](SPEC-06/T-06.09-rag-eval-fixed-c.md) RAG eval: Fixed C, Ragas-style metrics, re-ranker on/off | power-up | 06.04, 03.03, 03.04 | 2.5 h | todo |
| 52 | [T-07.01](SPEC-07/T-07.01-labelling-run.md) Labelling run (small-model trick) | power-up | 06.02, 06.06 | 2.5 h | done |
| 53 | [T-07.02](SPEC-07/T-07.02-finetune-modernbert.md) Fine-tune ModernBERT multi-head | power-up | 07.01 | 3 h | done |
| 54 | [T-07.03](SPEC-07/T-07.03-onnx-estimator-layer.md) ONNX export + classifier estimator layer | power-up | 07.02, 01.07 | 2.5 h | done |
| 55 | [T-08.08](SPEC-08/T-08.08-history-nav-motion.md) Chat history, collapsible nav, motion polish | power-up | 08.05 | 2 h | done |
| 56 | [T-09.04](SPEC-09/T-09.04-final-benchmark-refresh.md) Final benchmark run + refresh numbers ⭐ | core | 09.03 | 2 h | todo |
| 57 | [T-09.05](SPEC-09/T-09.05-demo-script-video.md) Demo script + video | core | 09.02, 09.03 | 2 h | todo |
| 58 | [T-08.09](SPEC-08/T-08.09-ui-redesign.md) UI redesign (BoardUI + Hairline) | power-up | 08.08 | 4 h | done |
| 59 | [T-08.10](SPEC-08/T-08.10-live-check-review-fixes.md) Live backend check + code-review fixes | core | 08.09 | 2 h | done |
