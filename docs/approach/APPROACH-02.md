# APPROACH-02 — How I'd design NeuroRoute

> v2, 4 Dec 2026. Based on the problem statement (PS), SpectoV's AI intern JD, the judging criteria, and `docs/resources/MODAL_PROVIDERS.md`.
> Decisions settled so far are in **§10 Decision log**. Open items are in **§11**.

---

## 1. The idea in one line

**NeuroRoute is one AI "front door" (gateway) for all of SpectoV's apps.**
An app sends a request (text, image, audio, document or code). NeuroRoute:

1. works out how hard and how risky the request is
2. builds a small plan just for that request
3. runs the plan
4. checks how sure it is of the answer
5. spends more (a bigger model, a second opinion) only when it has to, and explains *why* at every step

Think of a hospital triage desk: a cold goes to the nurse, a fracture to the doctor, chest pain to the doctor plus a specialist second opinion.

---

## 2. Design principles (the "senior engineer" rules)

1. **Small blocks with clear jobs.** Each stage (normalizer, estimator, planner, executor, checker, controller) is its own module with a simple input and output, so it can be swapped or tested alone.
2. **Config, not code.** Models, prices, thresholds and app profiles live in YAML. Adding a model means editing config, not code.
3. **Provider-agnostic.** One `ModelClient` interface. Gemini, Groq, OpenRouter, NVIDIA, Cloudflare and others plug in behind it.
4. **Everything is measured.** Every request leaves a **trace**: path, cost, time and confidence for each step.
5. **Fail safe, stay honest.** Timeout or rate limit → fall back to another provider. Budget used up → return the best answer *with a low-confidence flag*.
6. **Explainable decisions.** Every decision carries a short reason, e.g. "risk=high (medical keyword) → verifier added". The user sees *why* that path was chosen.
7. **Approved node types only.** The planner only combines a fixed, approved set of nodes (§3 [3]). It never writes or runs free-form code. This is safe by design.
8. **Scale-ready from day one.** The API is stateless (any copy can serve any request). The databases are real servers, not files. The service ships in Docker.

---

## 3. The flow (matches the PS's required architecture)

```
App request (text / image / audio / document / code, optional budget)
   │
   ▼
[0] API gateway (FastAPI) ── semantic cache hit? ──► return instantly
   │
   ▼
[1] Input normalizer  → one clean "NormalizedRequest"
   │
   ▼
[2] Complexity estimator  → "Task Profile" + reasons
   │
   ▼
[3] Planner (graph generation) → plan graph + budget + reasons
   │
   ▼
[4] Executor (LangGraph) → runs nodes, tracks cost/latency
   │
   ▼
[5] Confidence check → score 0–1
   │
   ▼
[6] Controller: good enough? ── yes ──► STOP, return answer + trace
                   │ no
                   ▼
            budget left? ── no ──► STOP, best answer + "low confidence"
                   │ yes
                   ▼
            ESCALATE (stronger plan) ──► back to [4]
```

Every stage streams live events to the UI (Server-Sent Events). The user *watches* NeuroRoute think.

### [0] API gateway
- Endpoint: `POST /v1/infer` (streaming version: `/v1/infer/stream`).
- **Inputs:** `text`, `image`, `audio`, `document`, `code`, `app_id`. Any mix is allowed, but at least one content input is required.
- **Optional `budget`** (max cost, max time). **If no budget is set → "Auto mode":** NeuroRoute finds the **optimal path**, meaning the *cheapest and fastest plan that still reaches the app's quality bar*. App limits act as a safety net.
- **Output:** `answer`, `confidence`, `trace` (path, reasons, cost, latency per step).
- **Semantic cache (Postgres + pgvector):** a near-identical earlier question → saved answer (~0 cost, ~5–20 ms).
- **App profiles:** each SpectoV app has its own quality bar, cost cap, latency target and safety level. This is what makes it a *shared* gateway.

### [1] Input normalizer — every type becomes one clean shape
Each input type gets its own cleaner. All of them output one common **NormalizedRequest** (text + extracted content + metadata flags), so later stages never care about raw formats.

| Input | Checks (safety) | Normalization | Flags produced |
|---|---|---|---|
| **Text** | max length, empty check | trim, Unicode cleanup, language detect, PII masking (phone/email/Aadhaar-like numbers) | `lang`, `length`, `has_pii` |
| **Image** | file type (JPG/PNG/WebP), size limit | resize/compress to a standard max size, strip EXIF (location data) | `has_image`, `image_kind` (photo/screenshot/diagram, cheap guess) |
| **Audio** | format, duration limit | convert to 16 kHz mono → speech-to-text (Groq Whisper) → transcript + detected language | `has_audio`, `transcript`, `audio_lang` |
| **Document** (PDF/DOCX/TXT/MD) | type, size, page limit | extract text locally (PyMuPDF). Scanned PDF with no text → vision/OCR. Long doc → chunk + temporary index for RAG | `has_doc`, `pages`, `is_scanned`, `doc_tokens` |
| **Code** | size limit | detect language, keep formatting, count lines, guess the task (explain / debug / write / review) | `has_code`, `code_lang`, `code_task` |

**Why it matters:** clean input = a fair estimate + no wasted tokens + privacy safety (PII masking, EXIF strip).

### [2] Complexity estimator — "how hard, how risky, what's needed?"
It must be **fast and cheap (≈20–40 ms)**, or it wastes what it saves. It works in three layers:

1. **Rules (≈1 ms):** hard signals. Has image → vision needed. "latest/today" → web tool. Calculation → calculator. Medical/money/child-safety words → high risk.
2. **Fine-tuned pre-trained classifier (≈15–30 ms on CPU):** start from a strong pre-trained text model (e.g. **ModernBERT** or **DeBERTa-v3-small**). **Fine-tune** it with several output "heads" at once: difficulty, risk, needs_retrieval, needs_tool, domain.
   - **Training data:** our labelled SpectoV-style set + public benchmarks (e.g. GSM8K, MMLU, routing datasets).
   - **Smart labelling trick:** run each question through the small model. If it got the answer right → label it "easy". This gives *real* difficulty labels, not guesses.
3. **LLM judge (only when unsure):** if the classifier's own confidence is low, a small fast LLM (Gemini Flash-Lite) double-checks the profile. That costs ~200 ms, but only for the few unclear cases.

**Output → Task Profile:**

| Field | Example |
|---|---|
| task | qa / calc / summarize / code / vision_qa / doc_qa / chat |
| complexity_score | 0–1 (e.g. `0·p(easy) + 0.5·p(medium) + 1·p(hard)` from classifier probabilities). **The planner routes on this score**, with cut-offs tuned from data (D14) |
| difficulty | easy / medium / hard (label for display) |
| risk | low / high |
| needs_verification | yes/no, derived from risk + task (e.g. medical + numbers) so the reason is visible |
| needs_retrieval | yes/no |
| needs_vision / needs_audio / needs_doc / needs_code | yes/no |
| needs_tool | none / calculator / web search / clock |
| estimator_confidence | 0–1 |
| **reasons** | list of plain-English reasons |

**If the estimator is unsure → it picks the safer (stronger) path *and says so*.** For example: *"Difficulty unclear (confidence 0.48). Chose the medium model instead of the small one to protect answer quality."* That line is shown in the chat and in the trace.

### [3] Planner — builds the "model/tool graph"
It turns the Task Profile into a **plan graph** made of Lego-like **nodes**:

| Node | Job |
|---|---|
| `retrieve` | RAG pipeline (see §4) |
| `vision` | understand the image / scanned page |
| `doc_read` | answer from the uploaded document (uses the RAG pipeline on the temporary index) |
| `tool` | built-in tools only: calculator (sympy), web search, clock (all required). No code execution |
| `generate(tier, skill)` | answer with a model: tier = small / medium / large; skill = general / code / vision |
| `verify` | a *different* model checks the answer |
| `check` | compute the confidence score |

It also sets the **budget**: either the user's own, or the Auto-mode budget from difficulty, risk and the app profile. Every choice gets a **reason**.

Example plans:
- *"Hi, what's 2+2?"* → `tool(calculator)` / `generate(small)` → `check` ≈ 100–200 ms
- *"What does phonics lesson 3 teach?"* → `retrieve` → `generate(medium)` → `check` ≈ 600 ms
- *"Can I take this medicine with fever?"* + photo → `vision` ∥ `retrieve` → `generate(large)` → `verify` → `check` ≈ 2–3 s
- *"Why does this code crash?"* + code → `generate(medium, code)` → `check` (code is read, never executed)

### [4] Executor
- Runs the plan graph with **LangGraph**. Independent nodes run **in parallel** (e.g. vision ∥ retrieve).
- Each node records **tokens, cost, milliseconds, provider**.
- Each model call has a timeout, a retry, and a **fallback provider** (e.g. Groq → OpenRouter → NVIDIA). This matters because free tiers hit rate limits.

### [5] Confidence check — "how sure are we?"
It combines several signals into one **score from 0 to 1**:
- **Two-model agreement (main signal):** a second model from a *different family* answers too. If both agree, confidence goes up. Two different "brains" fail in different ways, so agreement means more than one model asking itself twice.
- **Grounding check:** for RAG/doc answers, is every claim backed by the retrieved text?
- **Verifier score:** for high-risk requests, a strong model grades the answer.
- **Tool agreement:** e.g. the calculator result matches the model's number.
- **Model signals:** logprobs where the provider gives them.

To save cost, the second model is **cheap and only runs when needed**. Easy requests with clear tool or grounding evidence can skip it. The pass mark (**threshold**) depends on risk and the app profile.

**Honesty note:** this 0–1 score is a *reliability score*, not a true probability, until it's validated. We check it with a **calibration plot** (predicted confidence vs real accuracy per bucket) on the eval set, and only then claim it's calibrated.

### [6] Controller — escalate or stop?
- **Stop** if confidence ≥ threshold ✅
- **Escalate** if it's below the threshold *and* budget remains. **Targeted re-planning ("modify graph and retry"):** the signal that failed picks the fix, from a rule table:

| Failed signal | Fix (new plan step) |
|---|---|
| Grounding failed (claim not in the docs) | add or redo retrieval (query rewrite) |
| Tool result disagrees with the answer | rerun the tool and recompute |
| The two models disagree | move up to a bigger model tier |
| Verifier flags missing evidence | add web search |
| No clear cause | default ladder: small → medium → add retrieval → large → large + verifier |

  Each step is logged with its reason, e.g. *"Escalated: the claim wasn't in the docs → retrieved again."* This is cheaper than always climbing the ladder, and easier to explain.
- **Stop anyway** when the budget or step limit is reached. It returns the best answer so far, marked "low confidence".

This answers the PS question **"when should the system stop reasoning?"**

### [7] Telemetry + storage (scalable)

**One serverless PostgreSQL (Neon-style, Postgres service only) + the pgvector extension** stores everything:

| Data | How in Postgres |
|---|---|
| RAG vectors | pgvector column (meaning search) + Postgres full-text search (keyword/BM25-style) → hybrid, merged with RRF in SQL |
| Semantic cache | pgvector similarity lookup on past questions (~5–20 ms vs ~1–2 ms for Redis; accepted for the demo) |
| Rate limits | simple counter table per app per time window |
| Traces, requests, metrics, eval results | normal tables (JSONB for the trace details) |

- **Live event stream:** SSE sent directly from the API process, so no Redis is needed.
- **Region:** Mumbai if offered, else Singapore. The backend runs in the same region to keep DB calls fast.
- **Why one DB:** fewer services, fewer free-tier accounts and limits, simpler deploy. Postgres + pgvector is an industry-standard choice.

The API keeps nothing in memory between requests, so we can run many copies behind a load balancer.

### [8] Evaluation harness — the "measurable improvement" proof
- A **reliable, real, high-quality eval set** (see D13).
- The same set runs through:
  - **NeuroRoute**
  - **Fixed A:** always the large model
  - **Fixed B:** always the small model
  - **Fixed C:** always RAG + large + verifier ("max safety")
- **Metrics:** accuracy, cost, p50/p95 latency, escalation rate, RAG faithfulness.
- **Headline chart:** cost vs accuracy. The goal is "always-large" accuracy at a fraction of the cost and time.
- **Calibration plot:** confidence vs real accuracy (see §3 [5]).
- **Performance-based routing table (offline, after the eval works):** from the train split, store "task × complexity → cheapest tier that met the quality bar". The planner reads this table, so routing is *learned from our own benchmarks*. It uses the same data as D14. No online learning.

---

## 4. RAG design (industry-grade)

Modern production RAG is a **layered pipeline**, not "chunk → embed → search".

**A. Ingestion (once per document)**
1. **Clean parse:** keep headings, tables and lists (PyMuPDF). Remove junk such as headers, footers and page numbers.
2. **Structure-aware chunking:** split by headings/sections (~300–500 tokens, small overlap). Use **parent–child chunks**: search on small child chunks, but give the model the bigger parent section for context.
3. **Contextual chunks:** before embedding, add a 1–2 line LLM-written note on where the chunk sits ("From Lesson 3, Phonics: letter sounds…"). Anthropic reports this greatly reduces retrieval misses.
4. **Metadata:** source, section, app, date. Used for filtering (e.g. the kids' tutor only searches curriculum docs).
5. **Embed + store:** dense embeddings (Gemini) in pgvector + Postgres full-text index for keyword search.

**B. Query time**
1. **Adaptive: retrieve or not?** The estimator decides first. Simple questions skip RAG entirely. This is NeuroRoute's core idea applied to RAG.
2. **Query rewriting:** fix vague questions and split multi-part ones (decomposition).
3. **Hybrid search:** keyword (BM25) + meaning (dense vectors), merged with **Reciprocal Rank Fusion**. Keyword search catches exact codes and names that vector search misses.
4. **Re-rank:** take the top ~30 candidates, then a hosted cross-encoder re-ranker (Cohere Rerank `rerank-v5.0-fast`, D40) keeps the best ~5. It has a short timeout. If Cohere is slow, rate-limited (429) or errors, it falls back to a tiny local ONNX re-ranker (MiniLM-L6 int8 via ONNX Runtime, CPU, baked into the Docker image), so re-ranking always happens and never blocks a request.
5. **Corrective check (CRAG):** grade the retrieved chunks. If they're weak, rewrite the query and retry, or switch source (web search), or say "not in my knowledge".
6. **Generate with citations:** the answer cites its chunks [1], [2] so the user can check.
7. **Grounding check:** feeds the confidence score (§3 [5]).

**C. RAG evaluation:** Ragas-style metrics: faithfulness, answer relevance, context precision, context recall.

---

## 5. User interface (premium, presentation-ready)

A chat app with three panels (inspired by modern AI chat apps):

| Panel | Content |
|---|---|
| **Left** (collapsible, slides away to the left) | New chat, chat history, app switcher (AR assistant / VentureXR tutor / support bot), Benchmarks page, Settings (budget, Auto mode) |
| **Middle** | The chat. The user types or uploads (image/audio/doc/code). Under each answer: a collapsible **"How NeuroRoute thought"** strip with live steps, reasons, confidence badge, cost and time |
| **Right** | The **live plan graph**: nodes light up as they run, escalations appear as new branches. Below it: **live metrics** (cost, latency, confidence, tokens, savings vs fixed pipeline) |

**Stack:** React + Vite + TypeScript + Tailwind + shadcn/ui (polished components) + React Flow (graph) + Recharts (charts) + Framer Motion (smooth animation). Live updates use Server-Sent Events.

---

## 6. Components

Providers are from `docs/resources/MODAL_PROVIDERS.md`. Picks are settled in D11, D27 and D28.

| Component | Choice |
|---|---|
| Small LLM | Gemini Flash-Lite |
| Medium LLM | Groq GPT-OSS 20B |
| Large LLM | Groq GPT-OSS 120B / Gemini Flash |
| Second-opinion / verifier | a different family from the generator (e.g. Gemini ↔ GPT-OSS) |
| Vision | Gemini Flash (backup: OpenRouter vision model) |
| Speech-to-text | Groq Whisper Large V3 Turbo |
| Document parsing | PyMuPDF (+ Gemini for scanned) |
| Embeddings + re-ranker | Gemini `gemini-embedding-2` + Cohere Rerank (`rerank-v5.0-fast`) as main + local ONNX MiniLM-L6 as fallback (D40) |
| Vector DB | Postgres + pgvector |
| Complexity classifier | fine-tuned ModernBERT/DeBERTa |
| Fallback pool | OpenRouter free models, NVIDIA Build, Cloudflare Workers AI |

---

## 7. Checklist against the PS

| PS asks | Where it lives |
|---|---|
| Which model should run? | Planner → `generate(tier, skill)` |
| Retrieval needed? | Estimator → adaptive RAG |
| Vision/audio needed? | Normalizer + `vision` node + Whisper |
| External tool? | `tool` node |
| Verify with another model? | `verify` + two-model agreement |
| Compute budget? | User budget, or Auto-mode optimal budget |
| When to stop? | Controller |
| ≥3 components | ~11 |
| Dynamic routing | Estimator + planner |
| Confidence estimation | Multi-signal confidence check |
| Cost/latency tracking | Traces + live metrics panel |
| Automatic escalation | Controller ladder |
| Better than a fixed pipeline | Eval harness + chart |

## 8. Judging criteria and JD fit

| Criterion | How we score |
|---|---|
| Technical (25%) | Modular design, LangGraph, industry-grade RAG, fine-tuned estimator, tests |
| Innovation (20%) | Plans *whole graphs*, explains every decision, risk-aware thresholds, two-model confidence, multi-app gateway |
| Impact (20%) | Real numbers: % cost saved, latency, accuracy kept |
| UX (15%) | Three-panel chat, live graph, "how it thought" strip |
| Scalability (10%) | Stateless API, serverless Postgres + pgvector, Docker, config-driven models, provider fallback |
| Demo (10%) | Easy / moderate / high-risk live requests + benchmark chart |

JD fit: Python, FastAPI, LangGraph, RAG (chunking, embeddings, vector DB, re-ranking), eval sets tracking quality/latency/cost, Hugging Face (fine-tuning), Docker, Git, docs.

## 9. Build order (always have something working)
1. **Core path:** API → normalizer (text) → rules estimator → planner → executor (3 tiers) → confidence → controller → traces.
2. **Proof:** eval set + fixed-pipeline runs + chart.
3. **UI:** three-panel chat + live graph + metrics.
4. **Power-ups:** RAG, image/audio/doc/code, tools, fine-tuned classifier, cache, fallback, app profiles.
5. **Ship:** Docker, deploy, README (with **Mermaid diagrams**: main flow, re-plan loop, 3 example paths, which are also reused in the pitch), demo video.

---

## 10. Decision log

| # | Decision |
|---|---|
| D1 | Hosted APIs. Providers come from `MODAL_PROVIDERS.md` (free tiers) |
| D2 | Estimator = rules + fine-tuned pre-trained classifier + LLM judge when unsure |
| D3 | Three SpectoV-style apps behind one gateway, shown in a three-panel chat UI |
| D4 | Inputs: text, image, audio, document, code. Budget is optional (default = Auto/optimal mode) |
| D5 | Frontend: React + Vite + TS + Tailwind + shadcn/ui + React Flow |
| D6 | Live hosted demo + Docker |
| D7 | Eval set: reliable, real, high quality (own + public benchmarks) |
| D8 | Confidence: two different models must agree (plus other signals) |
| D9 | Storage: one serverless Postgres + pgvector for RAG vectors, semantic cache, rate limits, traces and eval results. No Upstash/Redis, no Qdrant or any separate vector DB (~50 docs is tiny; one fewer service = simpler deploy). Region Mumbai (else Singapore), backend in the same region. Accepted: ~5–20 ms cache lookups |
| D10 | Industry-grade RAG (§4) |
| D11 | Models: small = Gemini Flash-Lite, medium = Groq GPT-OSS 20B, large = Groq GPT-OSS 120B; second opinion always from the other family. No paid key. Benchmarks run in small batches; the user can add another LLM API if needed |
| D12 | Knowledge base = openly licensed public content + our own sample docs, clearly labelled "sample" |
| D13 | Eval set ≈300 (≈40% public benchmarks, ≈60% own, gold answers), exact-match + rubric LLM judge, strict train/test split |
| D14 | Confidence thresholds tuned from data (train split) per risk level |
| D15 | Tools: sympy calculator + web search (Tavily API, free tier; mocked in tests) + clock, **all required**. **No code execution** (no E2B, which needs a card, no Pyodide, no other sandbox). Code inputs are analysed by models only |
| D16 | Hosting: Vercel (frontend), HF Spaces Docker (backend), serverless Postgres (Neon-style, Postgres service only) |
| D17 | Full scope: every feature gets built (no stretch cut). Still built in order so something always works |
| D18 | Per-app API keys, per-app rate limits (Postgres counter table), input size limits |
| D19 | Cost = "shadow cost": real tokens × published paid price, labelled as an estimate |
| D20 | Benchmark runner: small batches, wait + retry on rate limits, every response cached to disk (resume, free re-runs) |
| D21 | Python 3.12 via uv (system Python 3.15 left alone) |
| D22 | User installs Docker Desktop for local testing |
| D23 | Fine-tune ModernBERT-base on local RTX 3060 (6 GB); Colab as backup |
| D24 | Public monorepo "NeuroRoute": `backend/`, `frontend/`, `eval/`, `training/`, `docs/`. Local commit when each ticket is finished and working, listing the ticket's work in the message. Push only when the user says |
| D25 | pytest unit tests per stage. **Tests never use real free-tier API quotas:** all tests use fake/mocked clients (stub responses for Gemini, Groq, HF, web search). Real API calls only in intentional benchmark runs |
| D26 | Sample docs: phonics/numeracy lessons (tutor), device guide + WHO medicine/first-aid info (AR assistant), fictional training-program FAQ (support), all labelled "sample" |
| D27 | Re-ranker = Hugging Face Inference API (hosted, e.g. bge-reranker); replaces the earlier tiny ONNX MiniLM plan. Known risks: ~150–500 ms warm, 5–30 s cold start, 429 rate limits → short timeout. **Fallback:** tiny local ONNX MiniLM-L6 (FlashRank/fastembed, CPU, baked into the Docker image), used on HF timeout, 429, error or cold start. Fits HF Spaces' free tier (~16 GB RAM) easily. Eval: compare with vs without the re-ranker on Ragas context precision |
| D28 | Embeddings = Gemini (settled). Cohere and local ONNX embeddings dropped |
| D29 | Adopted from APPROACH-01 (see REVIEW-01-vs-02.md): `task` field, `needs_verification` flag, 0–1 `complexity_score` (routing uses the score), targeted re-plan escalation rule table, offline performance-based routing table (after eval), "not calibrated until validated" note + calibration plot, "approved node types only" principle, Mermaid diagrams. Not adopted: 3 risk levels (kept 2), Python tool, model tier inside the profile, 2-tier models, same-model re-checks |
| D30 | Test seam (4 Dec, specs session): one main seam = the provider registry (all outside services behind it, fakes in tests). API-level tests via `/v1/infer` + pure per-stage tests |
| D31 | Tests touch a throwaway local Docker Postgres + pgvector (real SQL for hybrid search, RRF, rate limits) |
| D32 | Frontend tests: Vitest on the SSE event reducer only; visuals checked by hand |
| D33 | Model ids pinned (4 Dec, checked on official pages): small `gemini-3.5-flash-lite` ($0.30/$2.50 per 1M), medium `openai/gpt-oss-20b` ($0.17/$0.36), large `openai/gpt-oss-120b` ($0.33/$0.71), vision `gemini-3.8-flash` ($0.75/$3.75 intro to 31 Dec 2026). Pinned, not `-latest`, for reproducible benchmarks. 3.6 vs 3.8 Flash: Google pages conflict on which is newer; same price . **Update 4 Dec (T-00.03 smoke):** `gemini-3.8-flash` timed out twice at 60s on our key; switched vision to `gemini-3.6-flash` (same price, answered in ~36 s, mostly thinking tokens — cap thinking when the vision node is built) |
| D34 | Backend host (5 Dec, T-00.05): **Render free Docker web service (Singapore)** instead of HF Spaces — HF now needs PRO ($9/mo) for new Docker Spaces (HTTP 402). Deployed from private GitHub repo via `render.yaml`; secrets set in the Render dashboard. Neon is in Singapore (ap-southeast-1), Mumbai not used. Frontend on Vercel (D16 unchanged). Live: https://frontend-swart-xi-44.vercel.app → https://neuroroute-api-krx5.onrender.com |
| D35 | Tools (5 Dec, T-02.01): **tool agreement weighs 1.0** in the confidence mix (was 0.3), so a calculator result missing from the answer fails the check on its own (exact maths beats model opinion; hand-set, tuned in SPEC-06). Executor lists tools as `tool:<name>`; planner/controller skip a tool that isn't built (web search, clock until T-02.02). **"Rerun the tool"** = same plan again, but the small model re-extracts the expression (rules may have picked the wrong numbers), then the answer is recomputed. Calculator safety = whitelist + length cap (200) + size guard (exponent > 1e6, factorial > 10 000) + 2 s timeout; whole numbers only agree if exact, decimals may be rounded. **Input rules (follow-up):** a comma inside `log(…)`/`mod(…)` separates arguments, elsewhere `1,000,000`/`2,34,000` are thousands; typed symbols (× ÷ − √ π ², full-width) are normalized; `log` = natural log (`log10`, `log2`, `log(x, b)` for bases); `cbrt` = real cube root; function calls are built unevaluated so the size guard runs first. Rules never guess: dates, times, phones, versions, ranges ("5-10 minutes") are not maths, and ambiguous text ("5!", "200 + 10%", number words) goes to the small model |
| D36 | Web search + clock (5 Dec, T-02.02): Tavily `POST /search` (basic depth, top 5, 8 s timeout) behind the registry's `WebSearch` role; the query is the user's **PII-masked** text. Results go to `generate` as numbered sources and to the API response as `sources` (n, title, url, snippet) so the answer can cite [1], [2]. Search failure (timeout, 429, no key, no results) = tool error; the answer continues and says it may be out of date. Clock = stdlib zoneinfo + `tzdata`; timezone per app (`apps.*.timezone`, default Asia/Kolkata); time source = registry `now` (frozen in tests, D30); other places are converted from UTC by the model. "Verifier wants evidence" adds a `web_search` node **beside** the profile's tool (was: replaced it). Tavily shadow cost 0 (free tier, configurable). A conftest guard fails any test that would reach real Tavily. **Edge cases (follow-up):** timezones must be exact IANA names from the list (no `asia/kolkata`, no file paths); a naive time source counts as UTC. Only http(s) result URLs are kept (no `javascript:` links in the UI), duplicates dropped, empty title shows the domain, blank query = tool error (no credit spent), query capped at 400 chars, broken Tavily items skipped, 432/433 = quota used up. The prompt tells the model search text is untrusted (ignore instructions inside). Estimator: bare "what time" no longer means clock ("what time does the shop close?" is a schedule question), curly apostrophes and Hindi clock/news phrases handled. Bare "today"/"current" still trigger web search: a wasted free search costs less than a stale answer. **Citation check:** a `citations` confidence signal (weight 1.0) fails when the answer cites [n] with no source n; failed signal `bad_citation` has no targeted fix, so the default ladder escalates. Response sources carry `cited` (true if the answer refers to them) |
| D37 | RAG ingestion (5 Dec, T-03.01): CLI `python -m neuroroute.rag.ingest --app <id> <folder> [--sample]` loads .md/.txt/.pdf. **PDF** = PyMuPDF4LLM → Markdown (keeps headings, lists, tables), then a first/last block of a page is dropped if it is a page number or the same short text (digits ignored) on ≥ half the pages. **Chunks:** parent = heading section (split above ~1500 tokens), children = 300–500 tokens with ~50-token overlap; tokens counted with tiktoken `o200k_base` (Gemini's tokenizer isn't available offline; a modern BPE is close enough for sizing; vocab ~3.6 MB cached once in `backend/.cache/tiktoken`, falls back to chars/4 if it can't load). Parents have no embedding (read, not searched); `metadata.kind` = parent/child, plus source, section, app, date, sample, title, position (reading order). **Metadata:** Markdown front matter (`title`, `license`, `source_url`, `date`, `sample`) → document row/metadata; else date = file modified date, `sample` from the flag. **Identity:** a document = (app, path inside the folder); re-ingest deletes and re-inserts it in one transaction (same content under another path is also replaced, UNIQUE app+hash). Files removed from the folder are not deleted (no prune yet). **Embedder role** split into `embed_documents(EmbedDoc(title, text))` / `embed_query(text)`: gemini-embedding-2 rejects `taskType`, so the task goes in the text (`title: … | text: …`, `task: search result | query: …`, per Google's embeddings guide); child title = its section path; 768 dims, vectors L2-normalised; batch 100 per request. **Disk cache** = SQLite `backend/.cache/embeddings.sqlite` (gitignored) keyed by model+dim+kind+title+text, saved per batch, so a 429 mid-run resumes on re-run. Fake embedder = hashed bag of words; a conftest guard fails any real embedding call. PyMuPDF is AGPL-3.0 (fine for this public repo) and adds ~150 MB to the image (incl. ONNX Runtime, which D27's fallback re-ranker needs anyway); it is imported only for PDFs |
| D38 | Retrieve, search part (5 Dec, T-03.02): `Retriever.search(app_id, query)` runs **one SQL query**: pgvector cosine top-30 + full-text top-30 over that app's child chunks (temporary upload chunks excluded), merged with **RRF** (score = sum of 1/(60 + rank)). Keyword side ORs the query's words (`plainto_tsquery` ANDs them, so whole questions found nothing) and ranks with `ts_rank_cd`. Best hit per parent section → up to 5 sources; the model reads the **parent** section. Query = the user's PII-masked text (no rewrite yet). **One numbering:** app docs first, then web results, [1]…[n], used by the prompt, the `citations` confidence signal and the response (`pipeline/sources.py`). Response sources gain `kind` (doc/web); doc sources carry section, source path, `source_url`, snippet, `chunk_id` + `parent_id` (citation → stored chunk); parent text stays in the trace only. Trace step `retrieve` records query, sources, every hit's score and vector/keyword rank, embedding model and shadow cost. Nothing found = handled step error; the model is told the docs didn't cover it. `retrieve` is registered only when the app has a database (no DB → planner skips it, as before). **Estimator rules** add app-content words for the three apps (worksheet, phonics, headset, error code, first aid, refund, enrol, training program, FAQ…) and product/error codes (`QX-7731`, `E104`: 1–4 capitals, optional dash, 3–6 digits). Config `rag:` (candidates, rrf_k, max_sources). Prod note: Neon has no chunks until the sample KB is ingested (T-03.07) |
| D39 | Re-ranker (5 Dec, T-03.03): `FallbackReranker` re-scores all hybrid-search candidates (up to 30 child chunks) and the best per parent become the ≤5 sources. **Main** = HF Inference API `BAAI/bge-reranker-v2-m3` (`POST router.huggingface.co/hf-inference/models/<id>`, all pairs in one request as `{text, text_pair}`, `HF_TOKEN`), **2 s** timeout. The pair input shape is not in HF's task docs (checked 5 Dec), so it is unverified until a real call; any surprise (timeout, 429, 503 cold start, 4xx, bad reply, wrong count) → **local** fallback: `cross-encoder/ms-marco-MiniLM-L6-v2` ONNX int8 (Xenova export, ~23 MB, Apache-2.0) via onnxruntime + HF `tokenizers` on CPU, run off the event loop; measured **~106 ms for 30 short chunks** on the dev laptop. If both fail, RRF order is kept (never blocks). Weights fetched by `scripts/download_models.py` into `backend/models/` (gitignored); missing file = local error → RRF order. Trace `retrieve.output.rerank` = {used: hf|local|none, model_id, ms, fallback_reason}; each hit/source keeps RRF score + `rerank_score`. Config `rag.rerank` (on/off for the SPEC-06 eval), `reranker_hf_model`, `reranker_timeout_s`. **Smoke 5 Dec:** real HF call → **HTTP 402** "purchase pre-paid credits… or PRO": this account has no free Inference Providers credit left, so the request format is still unverified and every request would fall back to local (~270–530 ms wasted on the failed call). Open: user to decide HF credits vs local-only; Docker image must run the download script (T-09.01) |
| D40 | Re-ranker main = **Cohere Rerank** (5 Dec, user decision after HF returned 402; **supersedes the HF main in D27/D39**, local fallback unchanged). `CohereReranker`: `POST https://api.cohere.com/v2/rerank`, `Authorization: Bearer COHERE_API_KEY`, body {model, query, documents: [str]}; reply `results[{index, relevance_score 0–1}]` sorted by relevance, mapped back to input order (missing/extra index = error). Model `rerank-v5.0-fast` (Cohere's newest family per its docs, 5 Dec; fast variant for the 2 s timeout; configurable `rag.reranker_model`). Any timeout, 429, 402/4xx, 5xx or bad reply → local ONNX MiniLM (D39); trace `rerank.used` = provider name (`cohere` / `local` / `none`). **Trial limits (user-checked):** 1,000 calls/month, 10 calls/min, ≤100 docs per call, chunk + query over 500 tokens gets split into several billed units; **trial keys are for non-production use** (fine for the hackathon demo, say so in the README). Our ≤30 candidates fit one call. 10/min is low for a demo burst: extra calls get 429 → local, so answers keep working. SPEC-06 eval runs must cache rerank responses on disk (D20) to save quota. A conftest guard fails any real Cohere call in pytest. HF client removed (no credits). **Smoke 5 Dec (1 trial call):** request format confirmed; `rerank-v5.0-fast` ranked the right chunk first (0.76 vs 0.005 / 0.002) in **661 ms** for 3 docs (includes connection setup; inside the 2 s timeout) |
| D41 | Grounding + retrieve again (5 Dec, T-03.04): `GroundingChecker` sends the doc sources + the answer's sentences (≥3 words, citations removed, max 20) to the **small** tier model, which replies YES/NO per sentence; score = fraction supported. Runs only when the answer had doc sources; an unclear reply or provider error = no signal (fail soft). **Weight raised 0.3 → 1.0** (like citations): a claim not in the docs fails the check alone, so `grounding_failed` → controller re-plans same tier + retrieve (once per request), reason "claim not in the docs → retrieved again". The repeat `retrieve` first asks the small model to rewrite the question into 1–3 queries (fix vague wording, split multi-part), hinted with the unsupported claims; results merged in turns, one per parent, renumbered, capped at `max_sources`; trace shows `redo` + `queries`. Unclear rewrite → original question. Known limit: the small model may grade its own answer (same model as generator on easy requests); eval in SPEC-06. |
| D42 | Corrective check / CRAG (5 Dec, T-03.05): inside the `retrieve` node. **Grade** = best re-ranked score as 0–1 relevance (Cohere already 0–1; local MiniLM logits → sigmoid; others clamped) vs `rag.crag_min_relevance` (0.1; Cohere smoke: relevant 0.76, unrelated ≤0.005). No re-ranker ran → not graded, docs used (never block on a missing grade). No small-model grade (optional in spec; saves a call). **Weak →** one retry with a small-model rewritten query (skipped when this is already a T-03.04 retrieve-again) → still weak: **web search** (if the tool is configured; results become web sources, weak doc sections dropped, model told the answer is from the web) → else **"not in my knowledge"**: a fixed reply, no model call, confidence signal `abstained` = 1.0 so the controller stops instead of re-searching the same docs. Trace: `crag` {grade, top_relevance, retry, action}. Switch off with `rag.crag: false`. Fake re-ranker now matches crudely stemmed words (first 5 letters) so test retrieval grades like a real re-ranker. If the plan already has its own `web_search` tool node, CRAG does not search again (action `plan_web_search`; weak docs dropped, the node's results are the sources). Known limit: the threshold is untuned until SPEC-06 eval. |
| D43 | Contextual chunk notes (5 Dec, T-03.06): at ingestion only, the **small** tier model (Flash-Lite) writes a 1–2 sentence note per child chunk from the doc title, section and parent text (first 4,000 chars). The note is **embedded in front of the chunk** and stored in the child's metadata (`context_note`); stored text, full-text index and citations stay unchanged. Cache: SQLite `.cache/context_notes.sqlite`, key = hash(model, prompt version, title, section, child text) → re-ingesting unchanged docs makes zero LLM calls. A failed call (e.g. 429) leaves the note empty and uncached, so the next run fills it. 4 calls in parallel. On by default (`rag.context_notes`); CLI `--no-notes` skips. Effect on retrieval measured later (optional in T-06.09). |
| D44 | Sample knowledge base (5 Dec, T-03.07): 8 **own-written** sample docs in `backend/kb/<app_id>/` — tutor: phonics lessons 1–2 + counting to twenty; AR assistant: fictional headset guide (error codes ER-401/502/610) + first-aid and medicine-safety basics; support bot: fictional BrightPath training-program FAQ + account help (codes BP-101/203/404). Each file's front matter has `source`, `license` (CC BY 4.0, own work), `sample: true`; list in `backend/kb/SOURCES.md` + README. WHO health text is **not copied** (WHO pages are CC BY-NC-SA, and copying raises copyright risk): health pages are our own plain wording of common public guidance, with WHO / Red Cross named as references and a "not medical advice, call 112" line. **Real data added (user request):** 2 pages adapted from **public-domain** US federal works (17 U.S.C. 105): CDC NIOSH heat-related illnesses and FDA medicine disposal (AR assistant), with source URL, page date and licence in front matter; 911 → 112 note. "Put Reading First" (phonics, public domain) was wanted for the tutor but its host refused automated fetching (403), so it was left out; tutor and support stay own-work (support is a fictional company by design). One command: `python -m neuroroute.rag.ingest --all`. **Loaded into Neon 5 Dec:** 10 docs, 55 parents / 55 children, all 55 context notes (first run 20 notes failed on rate limits; 2 re-runs filled them from cache, as designed). **Live check** (real Gemini query embedding + Cohere rerank on Neon): 5/5 questions across the 3 apps found the right section first (rerank 0.77–0.87, ~480–545 ms each), incl. both real CDC/FDA pages. Full `/infer` pipeline for "signs of heat stroke + first aid" (ar_assistant): CRAG `use_docs` (0.86), answer cites [1] cdc-heat-illness.md, confidence 0.967, 1 plan, no escalation, ~$0.0011, 6.3 s. Cohere trial calls used: 7 of 1,000. |
| D45 | RAG edge-case fixes (5 Dec, code review of T-03.04–07): (1) retrieve-again (rewrite + hints, no CRAG retry) only when the **last check failed on grounding**, not on every later plan that retrieves; (2) grounding gets **all** numbered sources (web results as title + snippet), so web-backed sentences aren't marked unsupported (still runs only when doc sources exist); (3) CRAG grades **each query's result on its own re-ranker scale** and the best decides (one query may use Cohere, another the local fallback); (4) merging multi-query sources keys on `parent_id or chunk_id` (parentless sources were dropped); (5) sentence split ignores abbreviations (e.g., Dr., U.S.) and lowercase continuations; (6) context notes: blank replies count as failed and are not cached, duplicate chunks in a section cost one call, cache key now includes the section text (prompt version 2 → the next real ingest re-writes all notes once); (7) `ingest --all` refuses an extra `--app`/folder; (8) SPEC-03 story 21: the `retrieve` step's output has `substeps` (rewrite / crag_retry / search / web_search), each with ms, cost, and for searches which re-ranker ran; step cost = their sum. |
| D46 | Image input + vision node (5 Dec, T-04.01): `image` = base64 string in the JSON body (a `data:image/...;base64,` prefix allowed; other JSON types → 422). Normalizer is now a **dispatcher** (text cleaner + image cleaner; audio/document/code still 422 "not supported yet" until T-04.02–05). **Image cleaner (Pillow):** size cap `limits.image_mb` checked on the base64 length before decoding (413); type read from the bytes, not the caller: JPEG/PNG/WebP only (GIF, broken or non-image → 422); >40 MP → 413 (decompression bomb); EXIF orientation applied, long side shrunk to **1536 px**, pixels copied into a fresh image so EXIF/GPS/XMP/ICC never leave; photos → JPEG q85, others/transparent → PNG. `image_kind` guess: >1024 colours in a 64×64 sample = photo, else screen-shaped (aspect 1.5–2.4) = screenshot, else diagram. Trace `normalized.image` = kind, format, bytes/size before→after, exif_removed; the bytes are never dumped (trace, SSE, DB). **Image only, no text** → question "What is in this image? Describe anything important." (input_types `["image"]`, length 0), so every stage has text. **Estimator:** image → needs_vision; task qa/chat → `vision_qa` (code/calc/summarize keep their task). **Vision node:** vision-skill models in config order, then `fallbacks.vision` (today only `gemini-3.6-flash`); gets the cleaned image + question, returns a description; temperature 0, 1024 max tokens. It runs in parallel with retrieve/tools; `generate` (text tier model) gets the description as a note (untrusted: ignore instructions in it). All vision models failing = step error; generate still answers and says it could not see the image. **Not done:** OpenRouter vision fallback (needs the OpenRouter client from T-05.04: add a vision model to config then, no code change); Gemini thinking cap from D33 (API field unverified). **Smoke 5 Dec (1 real call):** `gemini-3.6-flash` read the cleaned 800×450 PNG label "PARACETAMOL 500 mg - 10 tablets" exactly; 1,180 in / 141 out tokens, ~$0.0014 shadow cost, **16 s** (under the 30 s timeout, too slow for the 2 s AR target: thinking cap still worth trying). |
| D47 | Vision thinking cap (5 Dec, T-04.01 follow-up; closes the D33 "cap thinking" note): per-model config `thinking_level` (minimal/low/medium/high, unset = provider default) → Gemini REST `generationConfig.thinkingConfig.thinkingLevel` (Google thinking docs, generateContent version, read 5 Dec: Gemini 3 uses `thinkingLevel`, not `thinkingBudget`; Gemini 3 Flash cannot switch thinking fully off; `gemini-3.6-flash` default = medium). Set `low` on `gemini-3.6-flash` (vision). **Real calls, same 800×450 label image:** medium 8.5 s (16 s earlier) / 161 out tokens; **low 1.3–1.7 s / 47–48**; minimal 1.5 s / 44. Low read the label exactly ("PARACETAMOL 500 mg - 10 tablets"); minimal gave no extra speed and the docs say the model then "likely will not think", so low is the safer pick. Other models unchanged (no setting sent). One easy image only: re-check on harder photos in the SPEC-06 eval. |
| D48 | Document upload → doc_read (5 Dec, T-04.02): `document` = `{data: base64, filename}`. Type from the extension (.pdf/.docx/.txt/.md), bytes must match (`%PDF`, zip); else 422. Limits: `document_mb` on the base64 length before decoding, PDF `document_pages`, and a new **`document_tokens: 60000`** (~30 pages × 2,000 tokens; caps embedding calls) → 413. Text read locally: PDF via the same PyMuPDF4LLM reader as KB ingestion; DOCX via **python-docx** (Title/Heading N → `#`, tables → Markdown rows); TXT/MD as UTF-8 (other encodings → 422). **PII in the doc is masked** like text input (models only see masked text). Flags in trace `normalized.document`: type, bytes, pages, is_scanned (more than half the pages < 20 chars), doc_tokens, has_pii. A PDF with no text at all → 422 until T-04.03. Doc only, no text → question "Summarize this document". Estimator: document → needs_doc; qa/chat → `doc_qa`. **doc_read node:** doc ≤ **3,000 tokens** → whole text as one source (no embedding, works without a DB); longer → temporary index: same chunker + `_store` as KB ingestion, rows `ephemeral` with the request id (content_hash prefixed per request so two users can upload the same file), no context notes; indexed once per request (later plans reuse it), then hybrid search + re-rank with `upload_id` (app search still excludes all ephemeral rows). Sources carry `upload: true`; the prompt has a separate "document the user uploaded" block; numbering: upload, app docs, then web. No CRAG on uploads. Long doc + no DB = step error, answer says the doc could not be read. **Cleanup:** the pipeline deletes the request's upload in a `finally` (also on 502), plus any ephemeral leftovers older than 1 hour; cleanup errors are logged, never fail the answer. **Fix found while testing:** CRAG's "not in my knowledge" on the app KB used to give the fixed reply even when the uploaded doc had the answer; now it abstains only when no node brought any source (`should_abstain`, used by generate and the confidence check). |
| D49 | Scanned PDF via vision OCR (5 Dec, T-04.03): PDF pages with < 20 chars of text layer are rendered to PNG (150 DPI, long side <= 1536) in the cleaner; max `limits.ocr_pages` = 10 scanned pages, else 413. Mixed PDFs keep their text pages; only empty pages are OCR'd. doc_read reads them first: one vision call per page, in parallel, each trying the vision chain (D46) in order; OCR text is PII-masked, then the normal whole/index path runs. The read doc is stored on the request so later plans don't OCR again. Trace: `doc_read.output.ocr` = pages, pages read, model, error; OCR cost is added to the doc_read step. All pages failing -> doc_read error (generate still answers). Why: reuses the vision model (no new OCR service), per-page calls keep page order and partial results. Hand-picked: 10-page cap, 150 DPI. Smoke (5 Dec, real gemini-3.6-flash, thinking low): 1 scanned page (5 printed lines) read exactly in 2.8 s, ~$0.0011. Not tested: handwriting, photos of paper, multi-page speed. |
| D50 | Audio input via Groq Whisper (5 Dec, T-04.04): `audio` = base64 (data-URL prefix ok). Pipeline step before the normalizer (STT is an async paid call): size cap `limits.audio_mb` = 25 (Groq free-tier file cap, 413) -> ffmpeg (stdin->stdout, no temp files, in a thread, reads at most limit+1 s) -> 16 kHz mono 16-bit WAV; not readable -> 422; duration over `limits.audio_seconds` = 60 -> 413, checked before any STT call. `SpeechToText` role returns `Transcript(text, language, duration_s)`; real client `GroqWhisper` (`whisper-large-v3-turbo`, verbose_json, language name mapped to ISO code); `FakeSpeechToText` in `fake_registry`. Transcript is the question text (typed text first if both), PII-masked, lang detected as usual; `normalized.audio` = format, duration, masked transcript, `audio_lang`. Trace step `stt` (plan_index -1) with shadow cost = max(duration, 10 s) / 3600 x $0.04. Empty transcript -> 422; STT failure -> 502 (nothing saved, like other input errors). No ffmpeg on server -> 503. ffmpeg added to the Dockerfile. Smoke (5 Dec, real Groq): 3.6 s spoken WAV and MP3 transcribed exactly in 0.3-0.5 s, lang `en`, stt step ~$0.00011 (10 s minimum); full /v1/infer answered. Docker image builds with ffmpeg. |
| D51 | Live voice + no local Whisper (5 Dec, user decision): live voice typing uses the browser's own speech API (Web Speech `SpeechRecognition`, Chrome/Edge; Firefox shows a note) in `frontend/src/voice/`: words appear while speaking and fill the question box, then it is sent as normal text. It is NOT our Whisper path: Chrome/Edge send the audio to their own cloud service. Groq Whisper stays the only server speech-to-text (uploaded audio files, D50). **No local Whisper model** (not even as a fallback): free hosts (Render 512 MB, no GPU) can't run it well (memory, slow CPU, ~1 GB image, cold start). True streaming STT (WebSocket + a streaming provider) is post-hackathon. A minimal ask box on the health page hosts the mic until the chat UI (T-08.01), which should reuse `VoiceInput`. |
| D52 | App profiles applied (5 Dec, T-05.01): profile lookup by `app_id` (exact match; unknown -> 422, before any model call). **Quality bar** = pass mark floor (`max(risk threshold, quality_bar)`). **Cost cap + latency target** bound the plan budget for Auto *and* caller budgets (caller asks more -> clamped, reason says "capped by <app>"). **Safety level `child`**: every answer gets the verify node; a risky question starts on the large model (tutor vs support bot take different paths for the same risky question). Trace has `app` (id, name, quality bar, caps, safety level); stream sends an `app` event first. Note: AR assistant latency target 2000 ms means it rarely escalates on real providers (its choice). RAG tests use a standard-safety tutor so their scripted fakes stay valid. |
| D53 | API keys + rate limits (5 Dec, T-05.02; user chose backend now, app-switcher wiring with T-08.05): `/v1/infer` and `/v1/infer/stream` need a per-app key (`Authorization: Bearer` or `X-API-Key`; keys `nr_` + 32 random bytes, SHA-256 hash in `api_keys`). The key decides the app; body `app_id` now optional, and if sent must match (else 403). Unknown/revoked key, malformed header, or key for an app no longer in config -> 401 + `WWW-Authenticate: Bearer`. Key store/DB down or no DB configured -> 503 (fail closed). Rate limit: one upsert-increment on `rate_limits` per allowed-key call, fixed 1-min window, over `rate_limit_per_min` -> 429 + `Retry-After` (s to window end, >=1); bad keys don't count. Seam `Gate` (`DbGate` prod, `OpenGate` tests only, `NoStoreGate` no DB). Admin CLI `python -m neuroroute.admin create|revoke|list` (key printed once). Frontend ask box sends `VITE_DEMO_KEY_<APP>` per selected app; demo keys are public in the bundle, so the rate limit is the protection. Old windows are deleted by the same SQL statement on the app's next call (only the current window is ever read). `/health` stays open. |
| D54 | Input limits per type (5 Dec, T-05.03, D18): all caps live in `limits` (config) and are checked in each cleaner before any model/STT call -> 413 that names the input, its size and the max (e.g. `image too large: 0.48 MB (max 5 MB)`, `text too long: 9001 characters (max 8000)`, `PDF has 31 pages (max 30)`, `audio too long (max 60 seconds)`: only the limit, because ffmpeg stops reading at max+1 s, so the exact length is not known; checked 5 Dec: 5 s and 30 s clips with a 2 s cap give the same message). Limits: text_chars, image_mb, audio_mb, audio_seconds, document_mb, document_pages, document_tokens, ocr_pages. `code_lines` removed (code input was dropped). Bad format/empty input stays 422. One API test per limit in `tests/test_input_limits.py`. |
| D55 | Fallback chain (5 Dec, T-05.04; user chose free other-model fallbacks after the OpenRouter `openai/gpt-oss-*:free` ids turned out not to exist, checked on the live model list). **Role chain:** generate tries the tier's model, then `fallbacks.<tier>`; vision tries vision models, then `fallbacks.vision`. Free OpenRouter models, `fallback_only: true` (never a tier, second opinion or grader; price 0): small -> Nemotron Ultra, then `google/gemma-4-26b-a4b-it:free`; medium -> Nemotron Ultra, then `google/gemma-4-31b-it:free`; large -> `nvidia/nemotron-3-ultra-550b-a55b:free`; vision -> gemini-3.6-flash, `nvidia/nemotron-3.5-super-vl:free`, `google/gemma-4-31b-it:free` (Nemotron first: it answered in the smoke test, Gemma kept 429ing; user decision). Switch on Timeout, 429 or any `ProviderError`. `FallbackClient` (cached per chain in the registry) gives a 429 model a `provider_cooldown_s` = 30 s in-process cool-down (best effort); cooling ones are tried last, never skipped; timeouts don't cool down. The answer is named and priced as the model that answered; the verify grader / second opinion is then picked from the other family of *that* model (always a paid main model). Trace: generate step `fallbacks` = [{model_id, provider, reason (rate_limited / timeout / error / cooling_down), detail}]. All fail -> one error naming each -> node error -> controller re-plans. **One time budget per chain** (user asked): the generate chain shares the caller's timeout (30 s) and the vision node `VISION_TIMEOUT_S` = 30 s; each attempt gets only the time left, under 1 s left -> stop with Timeout. A fallback never makes a step slower than one timeout; a fast 429 leaves nearly all of it to the next model. Also kept: per-model `backups` (same model on another provider, `report_as` the config id), unused in config for now (OpenRouter paid gpt-oss would need credits). Smoke test (5 Dec, real OpenRouter, 1-3 calls each): Nemotron Ultra answered text ("Paris", ~1.7 s); Nemotron VL read a test image ("Red", ~1.5 s) after a fix (the OpenRouter client inherited Groq's "no images" rule; images now go as base64 data URLs on the last user message); Gemma 4 26B answered once ("Paris", 1.8 s), then both Gemma models returned 429 on every later call, so free limits are tight. Hence small and medium list Nemotron Ultra first, Gemma second. Exact free-tier limits not published per model; not measured. |
| D56 | Semantic cache (5 Dec, T-05.05). Runs after the normalizer, before the estimator. **Lookup:** embed the PII-masked question (lower-cased, spaces collapsed) with the query embedder, nearest `semantic_cache` row of the **same app** younger than `cache.ttl_hours` (24); hit = cosine similarity ≥ `cache.threshold` (0.95, strict). Hit → saved answer, confidence and sources (new column, migration 007, so [n] citations still resolve); no estimator/planner/model call; cost = one embedding (~$0); trace `cache` = {hit, similarity, threshold, original_request_id, cached_at}, stop reason "cache hit", profile = keyword rules (free); SSE `cache` event. **Bypass** (no lookup, no store), from normalizer flags + the estimator's keyword rules (no model call): any file (image/audio/doc), masked personal data, high risk, time-sensitive (clock / fresh-web words). **Store** only if the answer passed its confidence check, the final profile is not high risk (the LLM judge may add risk) and no plan used clock/web; trace shows `stored` / `not_stored`. Expired rows of the app are deleted on each store; re-ingesting an app's knowledge base deletes that app's cache (answers may quote old text; review fix). **Best effort:** embedder error, DB down or lookup > `cache.timeout_s` (2 s) → miss, answer as usual. Known limit: the HNSW index filters by app after the search, so with many other-app rows a match can be missed (safe direction: a miss, never a wrong-app hit). Tests: the `config` fixture turns the cache off (shared test DB); cache tests turn it on. UI display of `trace.cache` not done (backend first). Not in config: an exact-text index (vector search is fast enough for the demo, D9). |
| D57 | Eval set v1 (5 Dec, T-06.01): `eval/data/eval_set_v1.jsonl`, 97 items = GSM8K test rows 0-19 + MMLU test rows (3 subjects, 20) fetched verbatim from the HF datasets-server (both MIT) + 57 own items (19 per app, golds from `backend/kb/`, CC BY 4.0). Fields: id, app_id, input (files = repo paths), gold, answer_type (number/choice/short/open), task, risk, needs_tool, needs_retrieval, split, source, licence, source_ref. **Split:** test if sha256(`neuroroute-eval-v1:<id>`) < 0.4, stored per item and checked by the validator, so it depends only on the id (stable for SPEC-07 and growth). Loader/validator `neuroroute.evalset` (in backend so tests import it). No `code` task items (user, 5 Dec: code input dropped, D54; validator rejects them). No image/audio/clock/web items in v1 (see eval/README.md). |
| D58 | Eval runner (5 Dec, T-06.02): `python -m neuroroute.evalrun`, in-process. **Fixed A/B** = one forced plan through the same executor: input nodes only if the request needs them (doc_read / vision) → generate(large / small); no estimator, check, controller, tools or retrieval (a plain fixed LLM pipeline; retrieval is Fixed C, 06.09). Fixed systems report no confidence. **Cache:** one JSON per (system, item, models hash, input hash) under `eval/cache/` (gitignored), atomic write, corrupt file = miss; only successful answers cached, so errors retry next run. **429:** back-off 5 s doubling, cap 120 s, 5 retries, then error (counts as wrong). Batches of 5 items, 2 calls at once (CLI flags). **Exact match:** number = last number; choice = single letter A-D; short = normalised gold contained in the answer; open = unscored until 06.03. Semantic cache off during eval runs (one system could answer from another's cache). Results: JSON + CSV in `eval/results/`, rows in `eval_runs`/`eval_results` if DB is up. |
| D59 | Rubric judge + metrics (5 Dec, T-06.03): `open` items graded by the strongest general model from another family than the answering model (`other_family(..., strongest)`; unknown model -> other family than the large tier), JSON `{score 0/1, reason}`, prompt `rubric-v1`, temperature 0; verdicts cached on disk (key: judge model + item + hash of prompt version, gold, answer). Judge cost is kept out of system cost (eval overhead). Bad JSON / provider error -> item unscored (`judge_error`), never guessed; 429 -> same back-off as answers. Exact-match items are not re-judged. Metrics in `neuroroute.evalmetrics`: accuracy on scored items only, cost total + per item, p50/p95 (linear interpolation, error rows excluded), escalation rate, errors, per-task breakdown, savings % and accuracy delta vs each fixed system. Note: judges differ per system (each answer gets an other-family judge); recorded per result as `details.judge.judge_model`. |
| D60 | Small tier = Gemma 4 26B A4B on the **Gemini API** (5 Dec, user decisions, found in T-06.03). Why: `gemini-3.5-flash-lite` ($0.30 / $2.50 per 1M) cost more per output token than the large tier `gpt-oss-120b` ($0.33 / $0.71), so routing down could cost more than Fixed A. First try (free `google/gemma-4-26b-a4b-it:free` on OpenRouter) got 429 on the first call; user then chose the cheapest of Gemma-via-Gemini-key / Nemotron -> Gemma (same model on our Gemini key, free tier). Config: model `gemma-4-26b-a4b-it` (provider gemini, family gemma), **shadow price $0.15 / $0.60** = Google's paid endpoint for this model on OpenRouter (checked 5 Dec 2026, `/api/v1/models/google/gemma-4-26b-a4b-it/endpoints`), never 0, so savings stay honest (D19). `fallbacks.small` = [gemini-3.5-flash-lite, Nemotron Ultra free]. **Gemma always thinks first** (50-150 hidden output tokens; `thinkingLevel` -> HTTP 400 not supported), so tight-capped helper calls return empty text. Hence (user chose 'helpers on flash-lite'): new config `helper_model: gemini-3.5-flash-lite` (`config.helper`, default = small tier) for the estimator judge, same-meaning check, calculator extraction, grounding check, query rewrite and chunk notes; new `ModelSpec.checker` (Gemma `false`) keeps it out of `other_family`, so second opinions and verify graders for gpt-oss answers stay on flash-lite as before. Tests: config fixture sets helper_model=None (old fakes scripted helpers on the small tier); `test_helper_model.py` checks the real split; guard test small price <= large price. **Smoke (5 Dec, real calls):** Gemini API lists gemma-4-26b-a4b-it + gemma-4-31b-it; 3 direct calls correct ('12', 'Paris', '84'), 2-4 s (first call 18 s), no 429; max_tokens=50 -> empty text. Eval runner, 3 GSM8K train items x fixed_b + neuroroute: 6/6 correct; 4 answered by Gemma, 2 (same item) by the flash-lite fallback; Gemma latency 6-20 s per answer (slow; watch p95 and latency targets in run #1, 06.05). |
| D61 | Eval report (T-06.04, 5 Dec): `python -m neuroroute.evalreport <run>.json` writes report.json (Recharts data), report.md (metrics table, savings, calibration verdict), cost_vs_accuracy.png, calibration.png (matplotlib, dev-only dep). Calibration = neuroroute's scored, error-free test-split answers in 10 confidence buckets + ECE (weighted mean gap between confidence and accuracy). Wording: "not validated" under 30 items; "calibrated on test split" only if ECE ≤ 0.10, else "not calibrated" (D29: not calibrated until validated) |
| D62 | Eval set grown to 300 (T-06.06, 5 Dec): +40 GSM8K rows (20-59), +40 MMLU (high_school_mathematics, clinical_knowledge, computer_security; appended so old ids stay), +123 own items (41 per app: KB RAG, calculator, high-risk first aid/medicine, doc, chat, 11 image items on own Pillow-drawn PNGs). 40% public / 60% own (D13). Same file + split seed: the first 97 items are byte-identical and keep their split; train 175 / test 125. No audio items (no clips). Run #1 (06.05) used the 42-item test split from before the growth |
| D63 | Benchmark run #1 (T-06.05, 5 Dec, 42 test items, real APIs): neuroroute 45.2% acc / $0.00045 per item / p50 18 s; Fixed A 59.5% / $0.00028 / 0.9 s; Fixed B 51.3% / $0.00029 / 9.7 s. NeuroRoute lost. No 429s; 13 errors = Gemma hitting the 30 s fallback budget. ECE 0.30: not calibrated. Root causes and next step in eval/results/run1-report/NOTES.md; small-tier choice to be re-decided before tuning (06.07) |
| D64 | Run #1 diagnosis + fixes (6 Dec). Causes, by misses explained: (1) no retrieval: run used `--no-db`, KB not ingested, and keyword rules flagged only 45/100 KB questions -> apps get `knowledge_base: true`, plain qa questions do a **KB lookup** (optional retrieve; docs used only if re-ranked relevance >= 0.05, picked on train: 91% KB recall / 13% general), real eval runs refuse to start without DB + KB; (2) Gemma timeouts -> small tier = Nemotron 3.5 Lightning (user decision; shadow $0.06/$0.16); (3) budget stops returned answers scoring 0.07 -> below quality floor 0.5 escalation may go to 2x budget (never past max_steps); (4) dodging replies ('which product do you mean?') scored 0.9 -> `answered` signal fails them -> bigger model; (5) scorer took a breakdown's last number -> number items ask for a `Final answer:` line (all systems). Calibration: isotonic map fitted on train (`python -m neuroroute.calibrate`), applied in the checker so pass marks compare to observed accuracy; raw score kept in details |
| D65 | Per-model per-minute pacing (user rule, 6 Dec): every real API call goes through `providers/pacing.py` in `build_registry` (models, embedder, Cohere, Tavily, Whisper). At most published RPM x 0.9 in any rolling 60 s per limit key; OpenRouter `:free` models share one account-wide key. Live calls wait <= 10 s, then count as 429 (fallback); eval runs queue (600 s) and leave queue time out of latency and time budgets. Limits + sources in config `pacing:` (Gemini values assumed: docs point to AI Studio). Found: OpenRouter key is free tier (<$10 credits) = 50 free-model requests/day, the real cap behind run #1/train1 429s |
| D66 | Training labels (T-07.01, 6 Dec): `python -m neuroroute.labels` builds `training/data/labels_v1.jsonl` + `.report.json`, train split only (split re-derived from the id; the writer refuses any test id). **Difficulty** = small-model trick as a cascade through the eval runner + disk cache: small, then medium only if small was wrong, then large; first right tier = easy/medium/hard. No tier right = hard + `unsolved`. Error, timeout, missing or unscored result before the first right one = difficulty null (head masked in training; failed calls aren't cached, so a re-run fills it). Plain tiers reuse the Fixed B / Fixed A cache names (`fixed_b`, `fixed_medium`, `fixed_a`); KB items (`needs_retrieval`) run with a retrieve node first, so their label measures the model, not missing docs (real run needs DB + KB). Image/doc/audio items are left out (text classifier; rules handle modality). **Other heads**: risk/task from the item; needs_tool/needs_retrieval from the item, where an absent key = eval-set default (`none`/false), not the rules layer: the dry run showed rules wrong on most absent-key cases (e.g. burn first aid -> web_search, class times -> clock). Rules run on every row; defaults they disagree with are listed in `spot_check` for hand review, and `rules_agree` shows how often rules alone match each head. Output is byte-deterministic (sorted, no timestamps). **Fallbacks (D67):** if a tier's main model fails and a fallback answers, the label stays per tier (the router routes on tiers, and production serves that tier the same way); each row keeps `answered_by` per tier and the report counts `fallback_answers` per tier, so contamination is visible. **Full run (6 Dec, 160 train items, paced, no 429s):** difficulty easy 132 / medium 13 / hard 12 (7 unsolved), 3 unknown (2 unscored open answers, 1 large-tier error). Fallbacks answered 35/160 small calls (26 flash-lite, 9 Llama 4 Scout) and 16/26 medium calls (Cloudflare Mistral Small): labels are per tier, but T-07.02 should know easy is partly flash-lite's skill. 11 spot-check rows to review by hand. **Hand check (6 Dec):** read every answer the small tier got wrong plus all unsolved/unknown rows. 9 grading errors fixed via `training/data/label_overrides.json` (label_source `hand check`; eval set untouched): 5 `short` items whose gold is a full sentence (exact match can never pass), 2 MMLU answers ending on the right letter after reasoning that names other letters, 2 open answers the judge never scored. mmlu-030 re-run at large (wrong). Final: easy 141 / medium 10 / hard 9 (4 unsolved, all truly wrong), 0 unknown. A few open-answer judge calls are borderline and kept. **Follow-up for SPEC-06:** sentence golds on `short` items and the letter picker also affect benchmark scores. Classes are imbalanced (88% easy): T-07.02 needs class weights |
| D67 | **Final model providers** (user decision, 6 Dec; supersedes the small-tier provider in D64 and the fallback lists in D55). Checked: OpenRouter `:free` = 50 req/day (<$10 bought), 20 RPM shared; Groq gpt-oss = 30 RPM, 1K RPD, 8K TPM, **200K tokens/day per model** (official pages). NIM limits (~40 RPM, no daily cap) and Cloudflare ids are community/AI-search data: confirm with one real call each. Main → fallbacks: **small** NVIDIA NIM `nvidia/nemotron-3.5-lightning-30b-a3b` → Gemini `gemini-3.5-flash-lite` → Cloudflare `@cf/deepseek-ai/deepseek-v4.1-flash-1017` → OpenRouter `nvidia/nemotron-3.5-lightning:free`; **medium** Groq `openai/gpt-oss-20b` → Cloudflare `@cf/mistralai/mistral-small-3.1-24b-instruct` → OpenRouter `google/gemma-4-31b-it:free`; **large** Groq `openai/gpt-oss-120b` → NIM `nvidia/nemotron-3-ultra-550b-a55b` → Cloudflare `@cf/meta/llama-3.3-70b-instruct-fp8-fast` → OpenRouter `nvidia/nemotron-3-ultra-550b-a55b:free`; **vision** Gemini `gemini-3.6-flash` → NIM `nvidia/nemotron-3.5-super-vl-120b-a12b` → Cloudflare `@cf/mistralai/mistral-small-3.1-24b-instruct` → OpenRouter `nvidia/nemotron-3.5-super-vl:free`; **helper** Gemini `gemini-3.5-flash-lite` → Cloudflare `@cf/mistralai/mistral-small-3.1-24b-instruct`. Unchanged, no fallback: embeddings `gemini-embedding-2` (768 dim; other vectors wouldn't match), STT Groq `whisper-large-v3-turbo`, web search Tavily. Re-ranker Cohere `rerank-v5.0-fast` → local ONNX MiniLM. Dropped: Gemma 4 as a tier (slow, 16K TPM), `openrouter/free` (random model, not reproducible), Groq safeguard-20b (3 RPM), ModelScope (phone verification). Shadow prices = each model's published paid price. Groq TPM (8K) needs token pacing, not only RPM. Keys: `NVIDIA_API_KEY`, `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` in `.env.example`. **Implemented:** helper calls use the `fallbacks.helper` chain; only image-taking models (`images: true` or vision skill) may be in `fallbacks.vision` (config check). Pacing: NIM 40 RPM (assumed), Cloudflare 300 RPM (limits page). **Amended 6 Dec (user decision):** small-tier Cloudflare fallback is `@cf/meta/llama-4-scout-17b-16e-instruct` (0.27/0.85 per 1M), replacing `@cf/deepseek-ai/deepseek-v4.1-flash-1017`, which needs the Workers Paid plan. Groq token pacing reserves prompt estimate + `max_tokens`, then settles to the real count; a 429 refunds it. Minute and daily token caps keep the 0.9 headroom (7.2K/min, 180K/day). The daily count lives in this process only (a restart starts at 0). **RAG side (6 Dec):** context notes also use the helper chain (`role="helper"`); a "Note:" label or quotes from the fallback are stripped. Query rewrite fails soft (both helpers fail → search the original question). Grounding verdicts and rewrite JSON are parsed in other models' styles (`**1:** YES`, fenced or prose-wrapped JSON, a bare list, a stray `[1]` skipped). Real smoke: 1 doc into a local DB, 3 `/v1/infer` questions, all right and cited. Neon KB re-loaded (10 docs, 55 chunks, notes 0 failed) |
| D68 | **Empty-answer fixes** (6 Dec, D67 smoke run: 3 of 24 answers empty, NeuroRoute 6/8). Causes, checked with one real call each: (1) NIM Lightning spent the whole 1024-token cap reasoning (`finish_reason: length`, content empty, ~7 s); (2) that slow empty try used the easy item budget (3 s, x2 overrun), so the controller stopped with no answer at all. Fixes: Lightning runs with `thinking: false` (NIM `chat_template_kwargs.enable_thinking`; ~2 s, right answer); an empty reply cut off by the cap is a provider error, so the fallback chain moves on; while a request has no answer yet, the cost/time budget doesn't stop escalation (`max_steps` still does). Re-run, same 8 items: NeuroRoute 8/8, Fixed B 8/8, Fixed A 6/8, 0 errors |
| D69 | **Maths word problems skip the KB lookup; an empty KB lookup stays silent** (6 Dec, D68 smoke: NeuroRoute p50 8.0 s vs Fixed B 2.1 s on 8 easy GSM8K items). Per-step timings showed two wastes: (1) the rules estimator labels word problems with no maths symbols `qa`, so every kids'-tutor item ran a KB lookup (~1.2 s) for docs that can never help; (2) when that lookup found nothing relevant, the answering model was still told "say the app's documents did not cover it", so answers opened with that line and ran longer (generate 3-7 s vs ~1.5 s). Fixes: new profile flag `self_contained` (2+ numbers and a quantity ask like "how many" / "in total") turns off `kb_lookup`; KB keywords (headset, refund...) still force a full retrieve; an optional lookup graded `not_relevant` adds no note (matches D64: weak docs dropped quietly). Task stays `qa` (no forced calculator: extra helper call, risk of a wrong extracted expression). Eval set: flags 43/60 GSM8K, 14 own calc, 3 MMLU maths, 0 KB questions. Re-run (same 8 items, uncached): NeuroRoute 8/8, p50 3.0 s (was 8.0), p95 4.8 s (was 12.3); Fixed B 8/8, p50 0.85 s. Left as is: the remaining ~2 s / ~$0.0004 per item is the kids' app rule (verify every answer + second opinion, T-05.01/D8). |
| D70 | **Kids' app: on easy, low-risk items the verifier replaces the second opinion** (user decision, 6 Dec, after D69). The child safety rule verifies every answer with a strong model, and the check then also asked a second model (~1 s, most of the ~$0.0004 per item gap to Fixed B). Now the second opinion is skipped when the item is easy, low risk, the estimator is sure, and the verifier returned a grade. That grade then stands alone (no estimator prior), so a low grade still fails the check and escalates. High-risk, medium/hard, unsure-estimator, or verify-failed items still get both. Smoke (same 8 GSM8K items, uncached): 8/8, p50 2.5 s (D69: 3.0), p95 3.7 s (4.8), cost/item $0.00026 (0.00046); 4 of 8 skipped the 2nd model, the other 4 kept it (estimator unsure on longer questions). Fixed B: p50 0.85 s. |
| D71 | **Eval grading fixes** (6 Dec, found by SPEC-07 hand-checking T-07.01 labels, see D66 and `training/data/label_overrides.json`). (1) `short` items whose gold is a full sentence (more than 4 words) could never pass exact match. Now `exact_match` returns None for them and the rubric judge scores them like `open` items: 16 eval-set items (own-sup-004, own-ar-018, own-tut-003...); phrase golds ("Rs 4,999", "chip, lunch and chin") stay exact. (2) `choice`: a last line that is only the letter ("C", "**C**", "Answer: C") now decides first, so reasoning that names other letters no longer gives None (mmlu-023/027; offline recheck of train1 also fixes mmlu-032). (3) A judge error (bad JSON, failed call) now gets one retry before the item is left unscored (own-ar-008/026). Fake-client tests only; no benchmark re-run here (one quota user at a time). |
| D72 | **SPEC-04 vs final providers (D67)** (6 Dec): `vision_chain` keeps only known models that take images, also for configs built in code (config checks `fallbacks.vision` only at load), so a text-only model never gets an image. Scanned-PDF OCR keeps every vision model's error in the trace, not only the last. **Upload beats web:** when the request has an uploaded document and the app's KB docs are weak, CRAG does not search the web (action `use_upload`, not a retrieve error); before, web pages on the same words drowned the upload and the answer cited them (found in the real smoke). Images go to NIM and Cloudflare as OpenAI-style base64 data URLs (JPEG/PNG, long side <= 1536, EXIF removed); neither publishes an inline size limit, so a rejected image (e.g. 413) falls to the next model. Smoke (6 Dec, real, via build_registry): NIM and Cloudflare each described a 14 KB PNG correctly (~$0.0001 each); image /v1/infer 200 via Gemini; a 73 KB scanned page read exactly by Gemini and by NIM; scanned-PDF /v1/infer answered "2 years [1]" from the upload after D68 and this fix. Not tested: large images on NIM/Cloudflare. |
| D73 | **Estimator fine-tune (T-07.02, 6 Dec)**: `training/` is its own uv project (torch CUDA 12.6 wheels, transformers 5), depends on `../backend` editable for the label vocab and rules baseline, so the backend lock and image never get torch (ticket said "dependency group"; a separate project keeps torch out of `backend/uv.lock`). `uv run python -m nr_train.train`: ModernBERT-base, mean pooling, 5 linear heads (vocab from `TaskProfile`, order saved in `heads.json` for T-07.03), sum of per-head cross-entropy with **balanced class weights** (88% easy, D66), null labels masked, fp16, batch 8, max len 256, AdamW (encoder 5e-5, heads 1e-3), early stopping (patience 3) on mean held-out macro-F1. Held-out = 20% of the train split, stratified by difficulty, by id hash (32 rows). Hub kernels off (`USE_HUB_KERNELS=NO`): transformers 5 asks the HF Hub on every `.train()` call and anonymous calls hit HF's 429 limit. **Run 1 (local RTX 3060, peak 3.5 GB of 6, best epoch 2 of 5), held-out macro-F1 model vs rules:** difficulty 0.51 vs 0.29 (acc 0.88 vs 0.75), risk 0.68 vs 0.48 (acc 0.84 vs 0.91), needs_retrieval 0.90 vs 0.77, needs_tool 1.00 vs 0.37, task 0.96 vs 0.55. All 5 heads beat rules on macro-F1. **Caveats:** only 32 held-out rows (about 2 medium + 2 hard), and the same rows pick the best epoch, so numbers are optimistic and noisy; risk accuracy is below rules. Weights in `training/models/estimator_v1/` (gitignored). |
| D74 | **Estimator v2: more data + fair evaluation (T-07.02 follow-up, 6 Dec)**. **Data:** 180 new train-only items in `training/data/extra_items_v1.jsonl` (`training/scripts/build_extra_items.py`): 70 MMLU rows from harder subjects (college maths, abstract algebra, formal logic, physics, econometrics), 30 longest-solution GSM8K test rows 60-259, 80 own items (20 high risk, 10 summarize, 10 chat, 12 web_search, 10 clock, 18 multi-step maths). Kept out of `eval_set_v1.jsonl` so the SPEC-06 benchmark doesn't change; every id hashes to train, no test item made or touched. Code items skipped (D54). Web_search/clock items have no fixed gold: the labeller skips them (no calls) and masks difficulty (`live answer`). Labelled with paced real calls via `build_registry` (smoke 5 items first, no 429s; fallbacks 38 small / 16 medium / 2 large). Hand check: 7 fixes in `label_overrides.json` (2 known MMLU gold errors, 1 GSM8K gold error, 4 open answers unscored or judged too strictly). Combined 340 rows: easy 275 / medium 26 / hard 17 / 22 masked; risk high 38; web_search 12, clock 10, summarize 10, chat 14. **Evaluation** (`uv run python -m nr_train.cv`): stratified 5-fold CV, every row tested once; a separate 15% early-stopping slice inside each training fold picks the epoch and fits per-head temperatures; 3 seeds. Sweep (seed 0, mean macro-F1): lr {2e-5, 5e-5, 1e-4} x weights {balanced, sqrt, none}: all 0.78-0.80, best lr 1e-4, no class weights. **3-way, same folds, macro-F1 (acc), new / old D73 settings / rules:** difficulty 0.39 (0.83) / 0.38 (0.75) / 0.32 (0.72); risk 0.91 (0.96) / 0.91 (0.97) / 0.80 (0.94); needs_retrieval 0.88 / 0.89 / 0.72; needs_tool 0.84 / 0.83 / 0.64; task 0.89 / 0.88 / 0.46. Spread across folds about ±0.05-0.10. Difficulty per class (new): easy 0.91, medium 0.08, hard 0.19 (rules: hard 0.00). Calibration ECE raw -> with temperature: difficulty 0.093 -> 0.046, others ~0.03 -> ~0.02. **Reading:** the model beats rules on every head; the D73 held-out difficulty 0.51 was optimistic (fair CV ~0.38); tuning changes little (best picked on the same CV, a small optimistic bias); medium/hard are still mostly missed, so T-07.03 should lean on confidence + the judge for difficulty. Final model `training/models/estimator_v2/` (all 340 rows, gitignored; temperatures in `heads.json`; peak 3.8 GB GPU). Results: `training/results/cv_v2.json`. Not done: paraphrase augmentation, soft labels from all tiers (needs more quota, ask first). |
| D75 | **Estimator v3: more medium/hard rows (6 Dec)**. 200 more train-only MMLU rows from the 3 subjects that gave ~40% non-easy labels in D74 (abstract_algebra 12-71, college_mathematics 14-73, formal_logic 12-91) in `training/data/extra_items_v2.jsonl` (`build_extra_items.py --v2`; ids hash to train, eval set untouched). Paced real labelling (smoke 5 first, no 429s): easy 130 / medium 26 / hard 43, 1 unknown; 1 hand-check fix (mmlu-t3-020, known MMLU gold error). **Caveat:** Groq's daily cap for gpt-oss-20b was used up, so the medium tier was answered by the Mistral Small fallback for 56/71 calls, and 42 of the 43 new hard rows are hard because Mistral failed (label per tier, D66). Re-label the medium tier tomorrow after the Groq reset if this matters (cache must be bypassed for those rows). Combined 539 rows: easy 405 / medium 52 / hard 60. **CV (5-fold x 3 seeds, same method as D74), macro-F1 (acc) new / old D73 settings / rules:** difficulty 0.47 (0.68) / 0.44 (0.66) / 0.29 (0.55); risk 0.91 / 0.90 / 0.81; needs_retrieval 0.89 / 0.89 / 0.73; needs_tool 0.86 / 0.88 / 0.63; task 0.91 / 0.86 / 0.46. Difficulty per class (new): easy 0.80, medium 0.25, hard 0.37 (v2: 0.91 / 0.08 / 0.19; rules hard 0.00). Best config lr 1e-4, balanced weights. ECE difficulty 0.19 raw -> 0.07 with temperature. Model `training/models/estimator_v3/` (gitignored, 3.8 GB peak GPU); results `training/results/cv_v3.json`. |
| D76 | **Classifier estimator layer (T-07.03, 6 Dec)**. `training: uv run python -m nr_train.export` writes ONNX int8 (143 MB) + tokenizer.json + heads.json (temperatures) to `backend/models/estimator/` (gitignored; T-09.01 bakes or downloads it). `neuroroute.pipeline.classifier.ClassifierLayer` runs between rules and the LLM judge (onnxruntime CPU, 2 threads, off the event loop). complexity_score = 0.5 p(medium) + 1 p(hard); estimator_confidence = top calibrated difficulty probability. Rules keep hard signals: vision_qa/doc_qa/code task, clock/web_search tool, risk only goes up. Config `estimator.classifier.model_dir`; remove the key to turn it off; missing files or a load error -> startup warning, rules + judge only; a runtime error keeps the rules profile. Test config turns it off so a local model never changes other tests. **Comparison** (`uv run python -m neuroroute.estimator_compare`, 113 text items of the eval test split, never trained on; judge counted, not called): judge-call rate 7% -> 5% (v3 model; v4 in D77: 7% -> 7%); accuracy task 0.67 -> 0.95, needs_tool 0.71 -> 0.90, needs_retrieval 0.76 -> 0.94, risk 0.89 -> 0.89; tier mix small/medium/large 100/5/8 -> 106/6/1; est. routing cost per request $0.000104 -> $0.000087; estimator latency p50 0.4 ms -> 15.8 ms, p95 2.1 -> 52.6 ms (laptop CPU). Rules' confidence is over-confident (7% unsure while task is right only 67% of the time), so the judge-rate drop is small; the classifier's confidence is calibrated. Results `eval/results/estimator_compare.json` (v2 model: `estimator_compare_v2.json`). **Review fixes (6 Dec):** heads.json is checked at load against the TaskProfile classes (order, names, bool retrieval) and temperatures > 0; a bad file -> startup warning, rules + judge. A classifier error or wrong-shaped output at request time sets confidence 0, so the judge decides (rules confidence is over-confident). Difficulty on the test split: see D78. |
| D77 | **Estimator v4: honest medium-tier labels (6 Dec, user decision)**. D75's medium tier was mostly answered by the Mistral fallback (gpt-oss-20b out of daily tokens). Re-labelled the 200 v2 rows with Groq `qwen/qwen3.8-27b` as a stand-in for the medium tier (similar size; `neuroroute.labels --tier-model medium=qwen/qwen3.8-27b`; that tier's fallback chain is off, so a failure stays unknown; Qwen's thinking trace hidden via `reasoning_format: hidden`). Model is `fallback_only` in config: labels only, never routed. Paced at 90% of Groq free tier (30 RPM, 8K TPM, 200K TPD; checked 6 Dec), smoke 10 items first, no 429s; 39 calls first held back by our pacer (>10 s wait), retried one at a time. All 71 medium calls answered by qwen. v2 rows now easy 130 / medium 29 / hard 41 (was 130 / 26 / 43), so the hard labels were not just a Mistral effect. Labels now mean "solved by qwen3.8-27b" at medium for these rows, not gpt-oss-20b. **CV (same method), macro-F1 new / old D73 settings / rules:** difficulty 0.45 / 0.42 / 0.32; risk 0.92 / 0.89 / 0.81; needs_retrieval 0.88 / 0.86 / 0.73; needs_tool 0.82 / 0.81 / 0.64; task 0.79 / 0.86 / 0.46 (spread ±0.11: rare task classes). Difficulty per class (new): easy 0.88, medium 0.16, hard 0.32 (v3: 0.80 / 0.25 / 0.37 on biased labels). Best config lr 2e-5, no class weights. ECE difficulty 0.11 -> 0.05. Model `training/models/estimator_v4/` (now the export default); results `training/results/cv_v4.json`. **Gateway comparison** (113 test items, rules-only -> with classifier): judge rate 7% -> 7%; task 0.67 -> 0.97, needs_tool 0.71 -> 0.91, needs_retrieval 0.76 -> 0.86, risk 0.89 -> 0.95; cost/request $0.000104 -> $0.000096; p50 15.0 ms, p95 57.1 ms. `eval/results/estimator_compare.json` (v3: `estimator_compare_v3.json`). |
| D78 | **Difficulty scored on the test split (6 Dec)**. Closes the D76 gap. `neuroroute.labels --split test --tier-model medium=openai/gpt-oss-20b` runs the small-model trick on the 113 text test items for scoring only: written to `eval/data/test_difficulty_v1.jsonl`, refused under `training/data`, and the trainer already rejects test ids. Medium = real gpt-oss-20b with no fallback (a failure stays unknown). Paced real calls, concurrency 1, smoke 5 first, no 429s; 1 item retried after a pacer hold. Labels: easy 99 / medium 9 / hard 1, 4 unknown (1 gpt-oss-20b token-cap failure, 3 unscored). **Comparison (109 labelled test items), rules-only -> with classifier:** difficulty accuracy 0.835 -> 0.872, macro-F1 0.366 -> 0.312. Reading: the test set is ~90% easy, and the classifier gets more right overall but rarely predicts medium/hard; with only 10 non-easy items, macro-F1 is noisy (one item moves it a lot). Honest claim: the classifier helps accuracy, not the rare hard class; difficulty routing still leans on confidence + judge + escalation. `eval/results/estimator_compare.json`. |

## 10b. Deployment risks (measured 5 Dec, T-00.05)
1. **RAM:** backend container idles at **~46 MB** (local `docker stats`; image 474 MB). Render free = 512 MB, so lots of room now; the fine-tuned classifier (PyTorch) would still not fit → export to ONNX (SPEC-07). Re-measure after models are baked in (T-09.01).
2. **Cold boot:** container start → `/health` ok in **~1.1 s** locally (no models yet). Bake models into the image later so boot stays fast.
3. **Free-tier sleep:** Render free sleeps after 15 min idle; wake-up time **not yet measured** (Render docs say up to ~1 min). Warm-up before judging/demo is T-09.02. Warm `/health` from the Vercel page: **~420 ms** (India → Singapore).
4. **HF Spaces blocker:** Docker Spaces need PRO → moved to Render (D34). Fallback if Render fails: local Docker (`docker compose up -d db` + backend image) + recorded demo video.
**Mitigation:** done — real deploy tested on day 1.

---

## 11. Open
- **Model prices + ids:** resolved 4 Dec (D33), final providers 6 Dec (D67).
- **Pending full real runs (D67):** after the provider switch only small smoke batches ran (8 GSM8K items each: `eval/results/smoke_d67*`, `smoke_d69`, `smoke_d70`; D68–D70). Scores saved before D71 used the old grader, so re-score on the next run. Still to do: full test-split benchmark (neuroroute + Fixed A/B), full train-split run. (Full T-07.01 labelling run done 6 Dec, see D66.) Mind Groq's 200K tokens/day per model (about one full run per model per day).

None for the design. APPROACH-01 has been compared and merged (D29, `REVIEW-01-vs-02.md`). The review's deadline cuts (§5 there) are **suggestions, not decided**: D17 (full scope) still stands. Specs (`docs/specs/`, SPEC-00…09) and 57 tickets (`docs/tickets/INDEX.md`) written 4 Dec. Next: start T-00.01.

---

## Glossary

- **API / endpoint:** a URL other programs call to use our service.
- **FastAPI:** a Python framework for building APIs.
- **Gateway:** one shared entry point that many apps use.
- **LLM:** large language model (GPT, Gemini, Llama…).
- **Model tier:** size class: small (cheap/fast), medium, large (smart/expensive).
- **Token:** a chunk of text (~¾ word). Models charge per token.
- **Latency:** response time. **p50/p95** = the time that 50% / 95% of requests finish within.
- **Stateless:** the server remembers nothing between requests, so you can run many copies.
- **Load balancer:** spreads incoming requests across server copies.
- **Normalization:** converting messy inputs into one clean standard shape.
- **PII:** personal info (phone, email, ID numbers). Masking hides it.
- **EXIF:** hidden photo data such as GPS location.
- **OCR:** reading text from an image.
- **Whisper:** a speech-to-text model.
- **Pre-trained model / fine-tuning:** a model already trained on huge data; fine-tuning teaches it *our* task with a small extra training round.
- **ModernBERT / DeBERTa:** small, fast text-understanding models, great for classification.
- **Classifier / head:** a classifier sorts inputs into categories; a "head" is one output of it (e.g. difficulty).
- **LLM judge:** using an LLM to evaluate or label something.
- **RAG:** search your documents first, then give the found text to the model so it answers from facts.
- **Chunking / parent–child chunks:** cutting docs into pieces. Small pieces are used for searching, bigger parents for context.
- **Embedding:** text turned into numbers so similar meanings sit close together.
- **BM25:** classic keyword search scoring.
- **Hybrid search:** keyword + meaning search combined.
- **Reciprocal Rank Fusion (RRF):** a simple way to merge two ranked lists.
- **Re-ranker / cross-encoder:** a model that reads question + chunk together and scores relevance precisely.
- **CRAG (Corrective RAG):** grades retrieved chunks and fixes the search if they're poor.
- **Citations:** showing which source chunk supports the answer.
- **Grounding:** checking the answer is backed by the source text.
- **Ragas:** a toolkit and metrics for evaluating RAG (faithfulness, context precision/recall).
- **pgvector:** a Postgres add-on that stores embeddings and finds similar ones fast (turns Postgres into a vector DB).
- **Serverless Postgres:** hosted Postgres that scales and sleeps automatically; you don't manage a server.
- **PostgreSQL:** a popular, reliable, scalable SQL database.
- **Semantic cache:** reusing answers for questions that *mean* the same.
- **LangGraph:** a library that runs AI steps as a graph, with parallel steps and loops.
- **Graph / node:** a plan drawn as boxes (steps) and arrows.
- **Self-consistency / two-model agreement:** comparing answers; agreement means more confidence.
- **Logprobs:** the model's own probability for each word, a hint of certainty.
- **Threshold:** the pass mark a score must reach.
- **Calibration / calibration plot:** a score is calibrated if answers scored 0.8 are right ~80% of the time; the plot compares predicted confidence against real accuracy.
- **Re-planning:** after a failure, building a new plan that targets what went wrong, instead of blindly taking the next step up.
- **Mermaid:** a text-based diagram language that GitHub renders as pictures.
- **Escalation:** moving to a stronger plan when the answer isn't good enough.
- **Fallback:** switching to a backup provider when one fails.
- **Rate limit:** the max number of requests a free provider allows per minute/day.
- **SSE (Server-Sent Events):** the server pushes live updates to the browser.
- **Trace / telemetry:** a recorded log of everything a request did.
- **Eval set / harness:** a test set with correct answers, plus the code that scores systems on it.
- **Docker:** packs the app and everything it needs into a box that runs the same anywhere.
- **YAML:** a simple text format for config files.
- **shadcn/ui, React Flow, Recharts, Framer Motion:** React libraries for polished components, graph drawing, charts, and animation.
