# Specs

All specs carry the `ready-for-agent` label. Tickets live in `docs/tickets/` (see `docs/tickets/INDEX.md`).

| Spec | Area | Depends on |
|---|---|---|
| [SPEC-00](SPEC-00-foundation.md) | Foundation: layout, config, ModelClient + registry, DB, API skeleton, early deploy | — |
| [SPEC-01](SPEC-01-core-routing-pipeline.md) | Core routing pipeline (text), `/v1/infer` + SSE | 00 |
| [SPEC-02](SPEC-02-tools.md) | Tools: calculator, web search, clock | 01 |
| [SPEC-03](SPEC-03-rag.md) | RAG | 00, 01 |
| [SPEC-04](SPEC-04-multimodal-inputs.md) | Image, audio, document, code inputs | 01, 03 (docs) |
| [SPEC-05](SPEC-05-gateway-hardening.md) | App profiles, keys, rate limits, input limits, cache, fallback | 01, 03 (cache embedder) |
| [SPEC-06](SPEC-06-eval-harness.md) | Eval harness, baselines, charts, tuning, routing table | 01, 03 (RAG metrics) |
| [SPEC-07](SPEC-07-fine-tuned-estimator.md) | Fine-tuned ModernBERT estimator | 01, 06 |
| [SPEC-08](SPEC-08-frontend.md) | Three-panel chat UI + Benchmarks page | 01 (+ 04, 05, 06) |
| [SPEC-09](SPEC-09-ship.md) | Docker, final deploy, README, demo | all |

## Test seams (agreed with the user, 4 Dec 2026 — D30–D32)
- **One main seam:** the provider registry. Every outside service (LLMs, embeddings, re-ranker, web search, Whisper) sits behind it; tests swap in fakes. API-level tests through `/v1/infer` + pure per-stage tests.
- **DB in tests:** throwaway local Docker Postgres + pgvector.
- **Frontend:** Vitest on the SSE event reducer only; visuals checked by hand.

The split follows HANDOFF §5 unchanged.
