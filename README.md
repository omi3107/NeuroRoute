# NeuroRoute

**One shared AI gateway that picks the cheapest model-and-tool path that is good enough, checks its own confidence, and escalates only when it has to.**
Solo entry for SpectoV SNH'26, AI track, problem **SNH-AI-02** (self-optimizing AI inference system).

- **Live demo:** https://frontend-swart-xi-44.vercel.app (backend: https://neuroroute-zaw4.onrender.com/health). Free hosting sleeps when idle; a keep-alive pings it during judging, but the very first request may still take ~1 min.
- **Demo video:** added with T-09.05 (`docs/demo/`).
- **Design and every decision:** [docs/approach/APPROACH-02.md](docs/approach/APPROACH-02.md) (§10 decision log D1–D82). Tickets: [docs/tickets/INDEX.md](docs/tickets/INDEX.md).

> Wording note: SpectoV's "gaps" below are our assumptions about AI teams like yours, not facts about SpectoV.

## Why

AI teams like yours often run several products (an AR assistant, a kids' tutor, a support bot) that each call one big model for every request. That usually means:
- **Cost and latency waste:** "What time is it?" and "explain this X-ray report" pay the same big-model price.
- **No reliability signal:** a wrong answer looks exactly like a right one.
- **Scattered orchestration:** each app re-builds retries, RAG, tools and safety on its own.

NeuroRoute puts one gateway in front of all apps. Each request gets a plan sized to it, every answer gets a reliability score, and weak answers are re-planned with a targeted fix.

## How it works

### Main flow (the PS pipeline)

```mermaid
flowchart LR
    A["App request<br/>text / image / audio / document"] --> N["Normalizer<br/>clean, limits, PII mask, STT"]
    N --> C{"Semantic cache<br/>hit?"}
    C -- yes --> OUT["Answer + trace"]
    C -- no --> E["Complexity Estimator<br/>rules + fine-tuned ONNX classifier<br/>+ LLM judge when unsure"]
    E --> P["Planner<br/>builds a model/tool graph"]
    P --> X["Executor (LangGraph)<br/>retrieve / tools / generate / verify"]
    X --> K["Confidence Checker<br/>reliability score 0-1"]
    K --> D{"Controller"}
    D -- "passed pass mark" --> OUT
    D -- "budget used" --> OUT
    D -- "failed signal" --> P
```

| Stage | What it does | Code |
|---|---|---|
| Normalizer | cleans each input type, enforces size limits (413), masks PII, speech-to-text for audio, PDF/DOCX text + OCR for scans | `backend/src/neuroroute/pipeline/normalizer.py`, `*_input.py` |
| Complexity Estimator | keyword rules → fine-tuned ModernBERT classifier (ONNX, CPU) → small LLM judge only if still unsure. Outputs task, difficulty, risk, needs_tool, needs_retrieval | `pipeline/estimator.py`, `classifier.py`, `judge.py` |
| Planner | turns the profile into a graph: which tier (small/medium/large), which nodes (retrieve, calculator, clock, web search, vision, verify), and a budget | `pipeline/planner.py` |
| Executor | runs the graph with LangGraph; every model call has a fallback chain across providers | `pipeline/executor.py`, `providers/` |
| Confidence Checker | combines signals: second-model agreement, verifier grade, tool agreement, citation check, grounding in the docs, non-answer check, logprobs | `pipeline/confidence.py`, `grounding.py` |
| Controller | stop, re-plan with a targeted fix, or stop on budget (returns best answer flagged "low confidence") | `pipeline/controller.py` |

Every stage streams to the UI live (Server-Sent Events), so the user sees *how NeuroRoute thought*: estimate, plan graph, each node's model, cost and time, the score, and why it stopped.

### Re-plan loop (escalation)

```mermaid
flowchart TD
    S["Answer scored"] --> Q{"score >= pass mark?<br/>low risk 0.70 / high risk 0.80"}
    Q -- yes --> STOP["Stop: return answer"]
    Q -- no --> B{"Budget left?<br/>money = hard limit, time = soft (2x cap)"}
    B -- no --> BS["Budget stop: best answer so far,<br/>flagged low confidence"]
    B -- yes --> F{"Which signal failed?"}
    F -- "grounding failed" --> R1["Redo retrieval"]
    F -- "tool disagreement" --> R2["Re-run the tool"]
    F -- "models disagree / non-answer" --> R3["Bigger tier"]
    F -- "verifier unhappy" --> R4["Add web search"]
    F -- "other" --> L["Default ladder:<br/>small, medium, medium+retrieve, large, large+verify"]
    R1 --> RUN["Run new plan"]
    R2 --> RUN
    R3 --> RUN
    R4 --> RUN
    L --> RUN
    RUN --> S
```

### Three example paths (from the live demo, 7 Dec)

```mermaid
flowchart LR
    subgraph EASY["Easy: How do I reset my password?"]
        direction LR
        e1["Estimate: easy, low risk"] --> e2["small model"] --> e3["check 0.84 >= 0.70"] --> e4["stop, ~$0.00005"]
    end
    subgraph MOD["Moderate: charged twice, how long is a refund?"]
        direction LR
        m1["Estimate: unsure, LLM judge,<br/>needs retrieval"] --> m2["retrieve KB FAQ"] --> m3["small model, cites [1]"] --> m4["grounding + score 0.76"] --> m5["stop, ~$0.0005"]
    end
    subgraph RISK["High risk: share my password with support?"]
        direction LR
        h1["Estimate: risk high<br/>(account-security rule)"] --> h2["generate + verify<br/>by a second model"] --> h3["pass mark 0.80"] --> h4["escalate if below"]
    end
```

Easy and moderate paths are copied from live traces (T-09.02 smoke table). The high-risk path is the **designed** path: the account-security rule was added after the live smoke rated this prompt low risk, and is tested in `backend/tests/test_estimator.py`.

### Models and tools

| Role | Main | Fallbacks |
|---|---|---|
| Small tier | NVIDIA NIM `nvidia/nemotron-3.5-lightning-30b-a3b` | Gemini `gemini-3.5-flash-lite` → Cloudflare Llama 4 Scout → OpenRouter Nemotron Lightning (free) |
| Medium tier | Groq `openai/gpt-oss-20b` | Cloudflare Mistral Small 3.1 → OpenRouter Gemma 4 31B (free) |
| Large tier | Groq `openai/gpt-oss-120b` | NVIDIA NIM Nemotron 3 Ultra → Cloudflare Llama 3.3 70B → OpenRouter Nemotron 3 Ultra (free) |
| Vision + scanned-PDF OCR | Gemini `gemini-3.6-flash` | NVIDIA NIM Nemotron 3.5 Super VL → Cloudflare Mistral Small 3.1 → OpenRouter Super VL (free) |
| Helper (grounding, estimator judge, same-meaning compare, query rewrite) | NVIDIA NIM `nvidia/nemotron-3.5-lightning-30b-a3b`, thinking off (D84) | Gemini `gemini-3.5-flash-lite` → Cloudflare Mistral Small 3.1 |
| Eval rubric judge (offline only) | strongest general model from another family than the answer: Groq `openai/gpt-oss-120b` or Gemini `gemini-3.5-flash-lite` | other-family models, strongest first; in `test3`/`test4` also NVIDIA Nemotron 3 Ultra, Cloudflare Llama 3.3 70B, Groq gpt-oss-20b |
| Speech-to-text | Groq `whisper-large-v3-turbo` | — |
| Embeddings | Gemini `gemini-embedding-2` | — |
| Re-ranker | Cohere `rerank-v5.0-fast` | local ONNX MiniLM-L6 (CPU), then plain RRF order |
| Estimator classifier | own fine-tuned ModernBERT-base, ONNX int8, CPU | rules + LLM judge |
| Tools | calculator (SymPy), clock (tzdata), web search (Tavily) | — |
| Storage | Neon Postgres + pgvector: RAG chunks, semantic cache, rate limits, traces, eval results | — |

Exact ids, prices and limits: [backend/config/neuroroute.yaml](backend/config/neuroroute.yaml) ("config, not code": add a model by adding an entry).

## Results

Every number here is copied from a file the eval harness wrote. **Measured** = from a real run on the 300-item eval set ([eval/README.md](eval/README.md): GSM8K + MMLU rows + our own items for the three apps). **Designed** = built and unit-tested, not yet measured end to end. Costs are estimates at the providers' published paid prices (we ran on free tiers).

### End to end: NeuroRoute vs fixed pipelines

| Run | Split | System | Accuracy | Cost / item (est.) | p50 / p95 latency | Escalation |
|---|---|---|---|---|---|---|
| **`test4` (7 Dec, final build, held out)** | test, 125 items | **NeuroRoute** | **87.2%** (109/125) | **$0.000181** | 3.8 / 14.2 s | 20.0% |
| `test3` (7 Dec, before D85/D86) | test, 125 items | NeuroRoute | 88.8% (111/125) | $0.000165 | 3.6 / 15.3 s | 19.2% |
| | | Fixed A (always large) | 80.8% (101/125) | $0.000488 (fair: $0.000279\*) | 2.8 / 22.3 s | 0% |
| | | Fixed B (always small) | 76.0% (95/125) | $0.000052 | 1.0 / 7.6 s | 0% |
| `train2` (6 Dec, tuning split) | train, 175 items | NeuroRoute | 88.2% (150/170) | $0.000358 | 3.6 / 64.3 s | 18.3% |
| | | Fixed A (always large) | 78.9% (138/175) | $0.000241 | 0.8 / 5.2 s | 0% |

Sources: [eval/results/test4.json](eval/results/test4.json) + [report](eval/results/test4-report/report.md), [test3.json](eval/results/test3.json), [eval/results/train2.json](eval/results/train2.json). Earlier runs: `test2` (same items, before the D84 cost fix: NeuroRoute $0.000347/item), `run1` (before the D64–D79 fixes).

What this honestly shows:
- **NeuroRoute beats always-large on both accuracy and cost** on the held-out test split: **+6.4 points**, and **35% cheaper** even at the large model's own price (\*Fixed A's gpt-oss-120b was rate-limited on 69/125 items and fell back to pricier Nemotron Ultra; $0.000279 re-prices all its tokens at gpt-oss-120b).
- **How the cost dropped (D84):** traces showed the confidence check was 56% of NeuroRoute's cost. Fix: helper calls on the cheapest model (Nemotron Lightning, no thinking), no second opinion when the calculator or the docs already back the answer, and short second-opinion replies. Cost/item fell 52% with the same accuracy.
- **Always-small is cheaper still** ($0.000052) but **11.2 points less accurate**. NeuroRoute pays ~3.5x that to get large-model-plus accuracy.
- All 375 answers graded (rubric judge falls back to another judge on rate limits or bad replies; judges listed under Models).
- \*Fair cost and fallback counts come from the report script ([report.md](eval/results/test4-report/report.md), "Fixed systems at their own model's price"). Fixed B also fell back on 17 items; at its own price it is $0.000027.
- **`test3` → `test4` (D85: high-risk answers always get the second opinion; D86 fixes):** cost +10% ($0.000165 → $0.000181; high-risk items +5%). Accuracy 88.8% → 87.2% (2 items). On the 17 high-risk items: 94.1% → 76.5% (3 items). Cause: 2 of 3 were *budget stops*: the answer scored confidence 0 but slow retrieval + the extra check passed the 2x time cap, so it stopped instead of escalating; the 3rd is judge noise (near-same answer, different judge). Open fix: never budget-stop a failing high-risk answer (APPROACH-02 §11).
- Fixed A / Fixed B rows are the same cached answers in `test3` and `test4`.

### Estimator: rules vs + fine-tuned classifier (held-out test split, 113 text items)

| Head | Rules only | + classifier |
|---|---|---|
| task accuracy | 0.673 | **0.965** |
| needs_tool | 0.708 | **0.912** |
| needs_retrieval | 0.761 | **0.858** |
| risk | 0.894 | **0.947** |
| difficulty accuracy | 0.835 | **0.872** |
| latency p50 / p95 | 0.5 / 2.8 ms | 21.9 / 79.1 ms (CPU) |

Source: [eval/results/estimator_compare.json](eval/results/estimator_compare.json) (D76, D78). Never trained on these items.

### Measured in production (T-09.01, T-09.02)
- Docker image boots to `/health` in ~2–3 s with both models baked in; idle RAM 347 MB with the classifier (fits Render free, 512 MB). D80.
- Live smoke: classifier runs on the server in 228–509 ms; the moderate example retrieved and cited the KB, score 0.76, 13.5 s end to end (US backend, DB in Singapore). D81, D82, smoke table in [T-09.02](docs/tickets/SPEC-09/T-09.02-final-deploy-warmup.md).

### Designed, not yet measured end to end
- Confidence is a **reliability score, not a probability**: calibration (ECE 0.110 on `test4`, target ≤ 0.10) is close but not yet good enough to call it calibrated.
- Semantic cache savings, per-app rate limits, fallback chains under 429s: unit- and integration-tested with fake clients, not benchmarked.

## Run it yourself

### Setup
Needs [uv](https://docs.astral.sh/uv/) (installs Python 3.12 itself) and Docker Desktop (local DB).

```bash
cp .env.example .env   # then fill in your keys; .env is gitignored
cd backend
uv sync                # install deps into backend/.venv
uv run python scripts/download_models.py   # local fallback re-ranker (~23 MB, not in Git)
```
The estimator classifier (`backend/models/estimator/`) comes with the repo via Git LFS (`git lfs pull`). Without it the gateway logs a warning and uses rules + judge.

### Database
```bash
docker compose up -d db                     # local Postgres + pgvector on localhost:5433
cd backend
uv run python -m neuroroute.db.migrate      # create/update tables in DATABASE_URL (safe to re-run)
uv run python -m neuroroute.rag.ingest --app support_bot kb/support_bot   # load an app's knowledge base
```
`DATABASE_URL` in `.env` picks the DB (Neon or the local one). Tests always use the local Docker DB, in a throwaway database they create and drop; DB tests are skipped if it isn't running.

### Run
```bash
cd backend
uv run uvicorn neuroroute.main:app --reload
# http://127.0.0.1:8000/health  -> {"status":"ok","version":"0.1.0","config_loaded":true,"db":"ok"}
uv run python -m neuroroute.admin create support_bot --label local   # prints an API key once
```
Ask a question (real model APIs, needs the keys in `.env`):
```bash
# answer + full trace as JSON
curl -s -X POST http://127.0.0.1:8000/v1/infer -H "content-type: application/json" -H "Authorization: Bearer <key>" \
  -d '{"app_id":"support_bot","text":"What is the capital of France?"}'
# same pipeline, each stage streamed live (normalized, profile, plan, node_start, node_end, confidence, escalate, final | error)
curl -sN -X POST http://127.0.0.1:8000/v1/infer/stream -H "content-type: application/json" -H "Authorization: Bearer <key>" \
  -d '{"app_id":"support_bot","text":"What is the capital of France?"}'
```
Frontend: `cd frontend; npm install; npm run dev` (real backend, set `VITE_API_URL` and `VITE_DEMO_KEY_*` in `frontend/.env.local`) or `npm run dev:mock` (fake events, no backend, no quota).

### Eval harness
```bash
cd backend
uv run python -m neuroroute.evalrun --dry-run          # fake clients, no quota: checks the whole harness
uv run python -m neuroroute.evalrun --split test --name myrun   # real, paced calls; writes eval/results/myrun.json/.csv
uv run python -m neuroroute.evalreport eval/results/myrun.json   # charts + report
uv run python -m neuroroute.estimator_compare          # rules vs classifier on the test split
```

### Tests and lint
```bash
cd backend
uv run pytest          # 1,300+ tests, fake clients only; no API quota used
uv run ruff check . && uv run ruff format --check .
cd ../frontend && npm test
```

### Docker image
Production image (T-09.01, D80), built from `backend/`. Model files in `backend/models/` are baked in at build time, so boot downloads nothing.
```bash
cd backend
docker build -t neuroroute-backend .                 # app image (non-root, no secrets)
sh scripts/check_image.sh neuroroute-backend         # size, user, no .env, models, boot, 512 MB cap, fallback
docker run --rm -p 7860:7860 --env-file ../.env neuroroute-backend   # keys only at run time
# full test suite inside the container (fake clients; local DB from docker compose):
docker build --target test -t neuroroute-test .
docker run --rm -e TEST_DATABASE_URL=postgresql://neuroroute:neuroroute@host.docker.internal:5433/neuroroute \
  -v "$PWD/../eval:/eval:ro" -v "$PWD:/backend:ro" neuroroute-test
```

## Deploy
- **Backend:** Render free Docker web service from `render.yaml`, **Oregon** (D82: Gemini refuses calls from Render Singapore). Git build; the estimator arrives via Git LFS (D81). Secrets live in the Render dashboard (names in `render.yaml`); at startup the log warns `missing API keys: ...` for any missing provider key (the app still starts; those calls fall back). Auto-deploy is off: Manual Deploy after a push.
- **DB:** Neon Postgres (Singapore). Run migrations and ingestion with `DATABASE_URL` set to Neon.
- **Frontend:** Vercel, from `frontend/`, env `VITE_API_URL` + `VITE_DEMO_KEY_SUPPORT_BOT` / `_AR_ASSISTANT` / `_VENTUREXR_TUTOR` (per-app demo keys; public in the bundle by design, rate-limited per app). Add the Vercel URL to the backend's `CORS_ORIGINS`.
- **API keys:** `/v1/infer*` needs a per-app key (`Authorization: Bearer <key>` or `X-API-Key`). `uv run python -m neuroroute.admin create|list|revoke` (only the SHA-256 hash is stored). Each app is limited to `rate_limit_per_min` → 429 + `Retry-After`.
- **Warm-up before a demo:** `python backend/scripts/warmup.py` (no keys, no model calls). Keep-alive: `.github/workflows/keepalive.yml` pings `/health` every 10 min until 14 Dec.

## Known limits
- **Free tiers:** Render free sleeps after 15 min idle (first request ~1 min) and has 512 MB RAM; Groq gpt-oss has 200K tokens/day per model, OpenRouter `:free` 50 requests/day. Under heavy use the fallback chains kick in, so answers may come from a backup model.
- **Latency:** the backend is in the US and the DB in Singapore (D82), and checks/judges add calls: p50 3.8 s, p95 14 s on `test4` (long tail = escalations and provider waits).
- **Cost:** costs are *shadow* estimates at paid prices; NeuroRoute is 35% cheaper than always-large (fair price) but ~3.5x always-small (see Results).
- **Confidence** is a reliability score, not a calibrated probability.
- **Held-out evidence:** `test4` is 125 items; 1 item = 0.8 points.
- **Knowledge base** is small own-written sample docs (fictional company) plus 2 public-domain pages; not real SpectoV content.
- **Safety:** high-risk answers get a stricter pass mark and a second check, but NeuroRoute is not a medical or security authority.

## Third-party disclosures
Every outside API, model, dataset and main library (hackathon rule). Used through the provider's API unless noted; the provider's terms apply.

| Kind | Name | Used for | Licence / terms |
|---|---|---|---|
| API | Google Gemini API: `gemini-3.5-flash-lite`, `gemini-3.6-flash`, `gemini-embedding-2` | small-tier fallback, helper fallback, eval judge, vision + OCR, embeddings | Google API terms |
| API | Groq: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `whisper-large-v3-turbo`; `qwen/qwen3.8-27b` (training labels only, D77) | medium + large tiers, speech-to-text | Groq terms; gpt-oss Apache-2.0, Whisper MIT (model weights) |
| API | NVIDIA NIM: `nemotron-3.5-lightning-30b-a3b`, `nemotron-3-ultra-550b-a55b`, `nemotron-3.5-super-vl-120b-a12b` | small tier, helper, fallbacks, eval backup judge, vision fallback | NVIDIA API terms |
| API | Cloudflare Workers AI: `@cf/meta/llama-4-scout-17b-16e-instruct`, `@cf/mistralai/mistral-small-3.1-24b-instruct`, `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | fallbacks | Cloudflare terms; Llama community licences, Mistral Small Apache-2.0 |
| API | OpenRouter (`:free`): `nvidia/nemotron-3.5-lightning`, `nemotron-3-ultra-550b-a55b`, `nemotron-3.5-super-vl`, `google/gemma-4-26b-a4b-it`, `google/gemma-4-31b-it` | last-resort fallbacks | OpenRouter terms; Gemma terms of use |
| API | Cohere Rerank `rerank-v5.0-fast` (trial key) | main RAG re-ranker | Cohere terms |
| API | Tavily Search | web search tool | Tavily terms |
| Model | `cross-encoder/ms-marco-MiniLM-L6-v2`, ONNX int8 from `Xenova/ms-marco-MiniLM-L-6-v2` | local fallback re-ranker | Apache-2.0 |
| Model | `answerdotai/ModernBERT-base`, fine-tuned by us (T-07.02), served as ONNX int8 | estimator classifier | Apache-2.0 |
| Dataset | GSM8K (`openai/gsm8k`), MMLU (`cais/mmlu`), via the HF datasets-server | eval items + extra training items | MIT |
| Data | own eval items and KB docs for the 3 apps (`backend/kb/`, fictional company) | eval set, RAG | own work, CC BY 4.0 |
| Data | CDC NIOSH "Heat-related Illnesses", FDA "Where and How to Dispose of Unused Medicines" (adapted) | KB pages | US government, public domain; per-file sources in `backend/kb/SOURCES.md` |
| Hosting | Render (backend), Vercel (frontend), Neon (Postgres), GitHub (code + LFS + Actions keep-alive) | deploy | provider terms |
| Browser API | Web Speech API (Chrome/Edge) | live voice typing; audio goes to the browser vendor's service, not ours | browser terms |
| Backend libs | FastAPI, Uvicorn, Pydantic, pydantic-settings, LangGraph, httpx, asyncpg, PyYAML, NumPy, ONNX Runtime, HF tokenizers, tiktoken, SymPy, tzdata, py3langid, Pillow (MIT-CMU), python-docx (MIT), PyMuPDF + PyMuPDF4LLM (AGPL-3.0) | gateway | open source |
| Tools | FFmpeg (LGPL/GPL binary, separate program), Docker images `python:3.12-slim`, `pgvector/pgvector`, uv (build only) | audio conversion, images | open source |
| Frontend libs | React, Vite, TypeScript, Tailwind CSS, tailwind-merge, React Flow `@xyflow/react`, Recharts, Motion, React Aria Components (Apache-2.0), BoardUI free components (copied by its CLI), Remix Icon (Remix Icon License 1.0), Hairline (MIT), Inter font (SIL OFL 1.1), Vitest | UI | open source / free plan |
| Training only | PyTorch, Hugging Face Transformers, safetensors, ONNX (separate `training/` project, not in the backend image) | fine-tune + export | open source |
| Dev | pytest, pytest-asyncio, Ruff, httpx2, Matplotlib | tests, lint, eval charts | open source |

## Layout
| Folder | What |
|---|---|
| `backend/` | FastAPI gateway (Python 3.12, uv): pipeline, providers, RAG, tools, eval harness |
| `frontend/` | React UI: streaming chat, live plan graph, metrics, benchmarks page |
| `eval/` | 300-item eval set, results, reports ([eval/README.md](eval/README.md)) |
| `training/` | estimator fine-tune: labels, ModernBERT multi-head, ONNX export ([training/README.md](training/README.md)) |
| `docs/` | research, approach + decision log, specs, tickets, demo plan |

## Glossary
- **Gateway:** one service all apps call instead of calling models directly.
- **Tier:** small / medium / large model; bigger = smarter, slower, pricier.
- **Estimator:** guesses how hard and how risky a request is before answering.
- **Plan / model-tool graph:** the steps chosen for one request (e.g. retrieve → small model → check).
- **Reliability score:** 0–1 mix of checks on an answer; not a true probability.
- **Pass mark:** the score an answer needs to be returned (0.70 low risk, 0.80 high risk).
- **Escalation / re-plan:** trying a stronger or better-targeted plan after a weak answer.
- **RAG:** retrieval-augmented generation; look up the app's documents, then answer from them with citations.
- **Re-ranker:** a model that re-orders search results by how well they answer the question.
- **Grounding check:** does each claim in the answer appear in the retrieved documents?
- **Fixed pipeline:** baseline that always uses one model (Fixed A = always large, Fixed B = always small).
- **Shadow cost:** what a call would cost at the provider's paid price, even if it ran on a free tier.
- **p50 / p95:** median latency / the slowest 5%.
- **ONNX:** a portable model format that runs fast on CPU without PyTorch.
- **Fallback chain:** backup models tried in order when one provider fails or rate-limits.
- **Git LFS:** Git add-on that stores big files (our model) outside normal history.
