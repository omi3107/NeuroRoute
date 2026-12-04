# HANDOFF — Specs and tickets for NeuroRoute

> Written 4 Dec 2026 for the session that turns the settled design into specs (`/mattpocock-skills:to-spec`) and then build tickets (`/mattpocock-skills:to-tickets`).

## 1. Context in 30 seconds
- **What:** NeuroRoute is a solo entry for SpectoV's SNH'26 hackathon, AI track, problem SNH-AI-02 ("Self-Optimizing AI Inference Architecture").
- **Goal:** top 10 (ideally top 3) → SpectoV internship.
- **Deadline:** submission **6 Dec 2026**, and nothing can change after it. Today is 4 Dec.
- **Product:** one shared AI **gateway** that SpectoV-style apps call (AR assistant, VentureXR kids' tutor, support bot).
- **Pipeline required by the PS:** Input → Complexity Estimator → Model/Tool Graph Generation → Execution → Confidence Check → Escalation/Termination.
- **Must demonstrate:**
  - ≥3 models/components
  - dynamic routing
  - confidence estimation
  - cost/latency tracking
  - automatic escalation
  - measurable improvement over a fixed pipeline
- **Judging weights:** Technical 25%, Innovation 20%, Impact 20%, UX 15%, Scalability 10%, Demo 10%.
- **The user:** a fresher CS student. Use short, simple words and define new terms (a glossary at the end of each doc).

## 2. Read these first (source of truth)
| File | Why |
|---|---|
| `CLAUDE.md` | Project rules (keys, disclosures, pitch wording, commit rule) |
| `docs/approach/APPROACH-02.md` | **The settled design.** §3 flow, §4 RAG, §5 UI, §6 components, §9 build order, **§10 decision log D1–D29** |
| `docs/approach/REVIEW-01-vs-02.md` | What was adopted from ChatGPT's approach (D29), plus deadline-risk notes |
| `docs/resources/MODAL_PROVIDERS.md` | Free providers per input type |
| `docs/research/*` | Hackathon, SpectoV, and existing routing systems (background only) |

Don't re-open settled decisions. If something in §10 truly blocks a spec, ask the user.

## 3. State of the repo
- Only `CLAUDE.md` and `docs/` exist. **No code and no git repo yet.** Git init belongs in the first foundation ticket.
- The user has **collected the API keys** (Gemini, Groq, OpenRouter, Tavily, Hugging Face, Neon) and **installed Docker Desktop**. Keys go in `.env` (gitignored), listed in `.env.example`. **Never read or print `.env`.**
- Machine: Windows 11, RTX 3060 Laptop 6 GB, Node 24, Python via **uv + Python 3.12** (D21).

## 4. Issue tracker (no GitHub tracker yet → local files)
The skills say "publish to the project issue tracker". Here, that means **local Markdown files**:
- Specs: `docs/specs/SPEC-<NN>-<slug>.md`, with the `ready-for-agent` label noted at the top.
- Tickets: `docs/tickets/SPEC-<NN>/T-<NN>.<MM>-<slug>.md`, one file per ticket. Each lists its **Blocked by:** edges (ticket IDs, across specs too).
- Index: `docs/tickets/INDEX.md` lists every ticket in build order with its blockers and a status column (`todo` / `doing` / `done`).
- If a skill asks you to run `/setup-matt-pocock-skills`, don't. Use this convention instead and tell the user.

## 5. What to produce
1. **Specs**, via `/mattpocock-skills:to-spec`: **one spec per area**. Suggested split (adjust if a better seam appears, and say why):
   - **SPEC-00 Foundation:** monorepo layout (D24), uv project, config YAML (models, prices, thresholds, app profiles), `ModelClient` interface + fake clients for tests (D25), Postgres + pgvector schema (D9), FastAPI skeleton + health check, `.env.example`, and an **early minimal deploy** (backend on HF Spaces + DB + frontend "hello" on Vercel) so deploy problems show up on day 1 (§10b).
   - **SPEC-01 Core routing pipeline (text):** normalizer (text), estimator (rules + LLM judge when unsure; Task Profile incl. `task`, `complexity_score`, `needs_verification`, reasons), planner (approved node types, budget / Auto mode), LangGraph executor (per-node tokens / shadow cost / ms), confidence check (two-model agreement + other signals), controller (targeted re-plan table + default ladder + budget stop), traces in Postgres, `/v1/infer` + SSE stream.
   - **SPEC-02 Tools:** sympy calculator, Tavily web search, clock (all required, D15). No code execution.
   - **SPEC-03 RAG:** ingestion (structure-aware + parent–child chunks, contextual notes, metadata, Gemini embeddings), hybrid search (pgvector + full-text + RRF), re-rank (HF API main + local ONNX MiniLM fallback, D27), corrective check, citations, grounding signal, sample + public knowledge base (D12, D26).
   - **SPEC-04 Multimodal inputs:** image, audio (Groq Whisper), document (PyMuPDF; scanned → vision), code (read only). Per-type normalization from §3 [1].
   - **SPEC-05 Gateway hardening:** app profiles, per-app API keys, Postgres rate-limit table, input limits (D18), semantic cache (pgvector), provider fallback chain.
   - **SPEC-06 Eval harness:** eval set (D13, strict train/test split), resumable batched runner with disk cache (D20), fixed baselines A/B/C, metrics, cost-vs-accuracy chart, threshold tuning (D14), calibration plot, offline routing table (D29).
   - **SPEC-07 Fine-tuned estimator:** ModernBERT multi-head fine-tune on the local GPU (D23), small-model labelling trick, ONNX export, swapped in behind the estimator interface.
   - **SPEC-08 Frontend:** three-panel chat UI (§5): left collapsible nav + app switcher, middle chat + "How NeuroRoute thought", right live React Flow graph + live metrics, Benchmarks page (D5).
   - **SPEC-09 Ship:** Docker image with baked models, final deploy + warm-up, README with Mermaid diagrams and **disclosure of every third-party API/model/dataset**, demo script/video.
2. **Tickets**, via `/mattpocock-skills:to-tickets`, run **in this same session** after the specs exist: **each spec gets its own tickets.**

## 6. Ticket rules (important)
- **Manageable size:** each ticket fits one fresh context window, about 1–3 h of work, with clear acceptance criteria and tests.
- **Vertical slices:** each finished ticket is runnable and verifiable on its own (CLAUDE.md: always keep a working, submittable build).
- **Proper sequence:** explicit `Blocked by:` edges. The order follows APPROACH-02 §9: core text path end to end first, then eval proof, then UI, then power-ups, then ship. Put the early minimal deploy in the first few tickets.
- **Tests:** pytest with fake clients only, never real free-tier quotas (D25). Real API calls only in intentional benchmark tickets.
- **Commit rule:** each ticket ends with one local commit listing the ticket ID and the work done in it. **No pushing** unless the user says so.
- **Every ticket carries:** ID, title, spec link, goal (1–2 lines), scope (in/out), acceptance criteria, tests, blocked by, decisions it relies on (D-numbers), and a rough effort estimate.
- Mark each ticket **core** (needed for a submittable demo) or **power-up**, so the user can see the critical path. D17 (full scope) still stands; this marking only shows order.

## 7. Done means
- `docs/specs/SPEC-00…09` (or your justified split) exist and follow the to-spec template.
- `docs/tickets/` has one folder per spec plus `INDEX.md` in build order, with blockers and the critical path highlighted.
- A short chat summary for the user: how many specs and tickets, the critical path, and any decision you had to ask about.
- **Don't write app code** and don't run `git init`. Those belong to the tickets.
