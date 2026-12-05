# SPEC-03 — RAG (retrieval-augmented generation)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §4 (D9, D10, D12, D26, D27, D28)
> Depends on: SPEC-01 (pipeline, node registry), SPEC-00 (DB schema). SPEC-02 web search is used by the corrective step when present.

## Problem Statement

Each SpectoV-style app has its own knowledge (lesson plans, device guides, FAQs). Models don't know it and make things up. Simple "chunk → embed → search" misses exact names and codes, loses context and gives no way to check the answer. Running retrieval on every request also wastes time.

## Solution

An industry-grade, layered RAG pipeline on the single Postgres + pgvector DB:
- **Ingestion:** clean parse → structure-aware parent–child chunks → contextual notes → metadata → Gemini embeddings + full-text index.
- **Query time:** adaptive (estimator decides) → query rewrite → hybrid search (vector + full-text, merged with RRF in SQL) → re-rank (Cohere Rerank, local ONNX MiniLM fallback; D40) → corrective check → generate with citations → grounding signal for the confidence check.
- **Knowledge base:** openly licensed public content + our own docs labelled "sample", per app (D12, D26).

## User Stories

1. As an end user of the kids' tutor, I want answers taken from the lesson docs, so that they match what is taught.
2. As an end user, I want citations [1], [2] linked to the source section, so that I can check the answer.
3. As an end user, I want "not in my knowledge" instead of a made-up answer when the docs don't cover it, so that I can trust the system.
4. As an app developer, I want my app to search only its own documents (metadata filter by app), so that the tutor never answers from the support FAQ.
5. As the developer, I want an ingestion command that loads a folder of docs (PDF, MD, TXT) for an app, so that the knowledge base is reproducible.
6. As the developer, I want parsing to keep headings, lists and tables and drop headers/footers/page numbers, so that chunks are clean.
7. As the developer, I want structure-aware chunks (~300–500 tokens, small overlap) with parent–child links, so that search hits small chunks but the model reads the bigger section.
8. As the developer, I want a 1–2 line LLM-written context note added to each chunk before embedding, so that retrieval misses drop.
9. As the developer, I want metadata (source, section, app, date, `sample` label) on each chunk, so that filtering and citations work.
10. As the developer, I want Gemini embeddings stored in pgvector and a tsvector full-text index, so that both meaning and keyword search run in one DB (D9, D28).
11. As the developer, I want ingestion to be idempotent (re-ingest replaces a document's chunks), so that I can re-run it safely.
12. As the developer, I want ingestion calls batched and cached, so that free-tier embedding quota is not wasted.
13. As the developer, I want the estimator's `needs_retrieval` to decide if `retrieve` runs, so that simple questions skip RAG.
14. As the developer, I want query rewriting (fix vague queries, split multi-part questions), so that search finds the right chunks.
15. As the developer, I want hybrid search merged with Reciprocal Rank Fusion in SQL, so that exact codes and meanings are both found.
16. As the developer, I want the top ~30 candidates re-ranked by a hosted cross-encoder (Cohere Rerank), keeping the best ~5, so that the model gets the most relevant text (D27, D40).
17. As the developer, I want the re-ranker to fall back to a local ONNX MiniLM-L6 on timeout, 429, error or cold start, so that re-ranking always happens and never blocks (D27).
18. As the developer, I want a corrective check that grades retrieved chunks and, if weak, rewrites and retries once, switches to web search (if SPEC-02 exists) or returns "not in my knowledge", so that bad retrieval is caught (CRAG).
19. As the developer, I want `generate` to receive parent sections numbered as sources and to cite them, so that citations map to real chunks.
20. As the developer, I want a grounding check that scores whether answer claims are backed by the sources, feeding the confidence score, so that "grounding failed → redo retrieval" works in the controller.
21. As the developer, I want each RAG sub-step (rewrite, search, re-rank, grade) in the trace with ms and cost and which re-ranker ran, so that RAG is measurable.
22. As the developer, I want a sample knowledge base for all three apps (phonics/numeracy lessons; device guide + WHO medicine/first-aid info; fictional training-program FAQ), all labelled "sample", so that the demo has real content (D26).
23. As the developer, I want the licence and source of each public doc recorded, so that the README can disclose them.
24. As a judge, I want a demo question whose answer shows citations and a "retrieved again" escalation, so that RAG quality is visible.
25. As the developer, I want a `doc_read` path that reuses this pipeline on a temporary per-request index, so that SPEC-04 uploaded documents work the same way.

## Implementation Decisions

- **Modules:** `Ingestor` (parse → chunk → contextualise → embed → store), `Retriever` (rewrite → hybrid search → re-rank → grade → sources), `GroundingChecker`. `retrieve` and `doc_read` node handlers call `Retriever`.
- **Parsing:** PyMuPDF for PDF; Markdown/TXT split by headings.
- **Chunking:** heading-based sections as parents; children ~300–500 tokens with small overlap; children store `parent_id`.
- **Contextual notes:** small model (Gemini Flash-Lite) at ingestion only; cached by content hash.
- **Embeddings (D28):** Gemini embeddings behind the `Embedder` role; batch + disk cache.
- **Hybrid search:** one SQL query: pgvector cosine top-K and `ts_rank` full-text top-K, fused with RRF (k≈60), filtered by app metadata.
- **Re-ranker (D27):** `Reranker` role with two implementations: Cohere Rerank `rerank-v5.0-fast` (short timeout; D40 replaced HF) → local ONNX MiniLM-L6 int8 (ONNX Runtime, CPU) fallback. Which one ran is recorded.
- **Corrective check:** relevance score threshold on re-ranked results (+ optional small-model grade); one retry max.
- **Grounding:** small model checks each answer sentence against sources → fraction supported (0–1).
- **Temporary index for uploads:** chunks stored with a `request_id`/`ephemeral` flag and cleaned up after the request (or TTL).
- **Knowledge base files** live in the repo (sample docs + licence notes).

## Testing Decisions

- **Seam:** fake `Embedder` (deterministic vectors, e.g. hashed bag-of-words) and fake `Reranker`/LLM in the provider registry; real Docker Postgres for hybrid search and RRF SQL (agreed with the user).
- **Tests:** chunker (headings → parents/children, sizes); RRF ranking on a known small corpus; app filter isolation; re-ranker fallback when HF fake raises 429/timeout; corrective check returns "not in my knowledge" for unrelated questions; API-level test that a retrieval question produces citations and a grounding signal.
- **Ragas-style metrics** live in SPEC-06, not here.
- **Prior art:** SPEC-01 API tests; SPEC-00 DB fixture.

## Out of Scope

- A separate vector DB (Qdrant, Pinecone, FAISS) (D9). Cohere / local embeddings (D28).
- Multi-tenant document upload UI for admins (ingestion is a CLI).

## Further Notes

- Contextual notes and CRAG cost extra calls; REVIEW §5 suggests deferring them if time is short. D17 still stands, so they are separate tickets after the basic retrieve path works.
- Eval for re-ranker on vs off (Ragas context precision) is in SPEC-06.

## Glossary

- **RAG:** search your docs first, then let the model answer from what was found.
- **Parent–child chunks:** small pieces for searching, bigger parent sections for the model to read.
- **pgvector / tsvector:** Postgres column types for meaning search and keyword search.
- **RRF:** Reciprocal Rank Fusion, a simple way to merge two ranked lists.
- **Cross-encoder re-ranker:** a model that reads question + chunk together and scores relevance.
- **ONNX:** a model file format that runs fast on CPU without PyTorch.
- **CRAG:** corrective RAG; grade results and fix the search if they're poor.
- **Grounding:** checking the answer is backed by the sources.
