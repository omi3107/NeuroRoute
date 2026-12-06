# NeuroRoute

Self-optimizing AI inference gateway — solo entry for SpectoV SNH'26, AI track (SNH-AI-02).
One shared gateway that picks the cheapest model/tool path that is good enough, checks confidence, and escalates when needed.

> Status: early build. Design: `docs/approach/APPROACH-02.md`. Tickets: `docs/tickets/INDEX.md`.

## Layout
| Folder | What |
|---|---|
| `backend/` | FastAPI gateway (Python 3.12, uv) |
| `frontend/` | Web UI (later) |
| `eval/` | Eval set + harness (later) |
| `training/` | Estimator fine-tune (SPEC-07): labels, ModernBERT multi-head training ([training/README.md](training/README.md)) |
| `docs/` | Research, design, specs, tickets |

## Setup
Needs [uv](https://docs.astral.sh/uv/). uv installs Python 3.12 itself.

```bash
cp .env.example .env   # then fill in your keys; .env is gitignored
cd backend
uv sync                # install deps into backend/.venv
uv run python scripts/download_models.py   # local fallback re-ranker (~23 MB, not in Git)
```

## Database
Postgres + pgvector. Local copy via Docker (needs Docker Desktop running):

```bash
docker compose up -d db                     # local DB on localhost:5433
cd backend
uv run python -m neuroroute.db.migrate      # create/update tables in DATABASE_URL (safe to re-run)
```

`DATABASE_URL` in `.env` picks the DB (Neon or the local one). Tests always use the local Docker DB, in a throwaway database they create and drop; DB tests are skipped if it isn't running.

## Run
```bash
cd backend
uv run uvicorn neuroroute.main:app --reload
# open http://127.0.0.1:8000/health  -> {"status":"ok","version":"0.1.0","config_loaded":true,"db":"ok"}
```

Ask a question (uses real model APIs, so it needs the keys in `.env`):
```bash
# answer + full trace as JSON
curl -s -X POST http://127.0.0.1:8000/v1/infer -H "content-type: application/json"   -d '{"app_id":"support_bot","text":"What is the capital of France?"}'
# same pipeline, each stage streamed live as Server-Sent Events
# (normalized, profile, plan, node_start, node_end, confidence, escalate, final | error)
curl -sN -X POST http://127.0.0.1:8000/v1/infer/stream -H "content-type: application/json"   -d '{"app_id":"support_bot","text":"What is the capital of France?"}'
```

## Test and lint
```bash
cd backend
uv run pytest          # tests use fake clients only; no API quota used
uv run ruff check .
uv run ruff format --check .
```

## Docker image
Production image (T-09.01, D80), built from `backend/`. Model files in `backend/models/` (estimator from `training/`, re-ranker from `scripts/download_models.py`) are baked in at build time, so boot downloads nothing. Missing estimator → startup warning, rules + judge only.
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
- **Backend:** Render free Docker web service from `render.yaml` (Singapore). Note: Render builds from Git, where `models/` is not stored, so that build has the re-ranker (fetched at build) but not the estimator classifier; see D80 for the options. Secrets live in the Render dashboard; set every key in `render.yaml`. At startup the log warns `missing API keys: ...` for any provider key not set (the app still starts; those calls fall back). Auto-deploy is off: use Manual Deploy after a push.
- **DB:** Neon Postgres (Singapore). Run migrations with `DATABASE_URL` set to Neon.
- **Frontend:** Vercel, from `frontend/` with `VITE_API_URL` = backend URL. Local: `cd frontend; npm run dev` (real backend) or `npm run dev:mock` (fake SSE events, no backend, no API quota); tests: `npm test`. Add the Vercel URL to the backend's `CORS_ORIGINS`.
- **API keys (T-05.02):** `/v1/infer*` needs a per-app key (`Authorization: Bearer <key>` or `X-API-Key`). Create one per app with `uv run python -m neuroroute.admin create <app_id> --label demo` (printed once; only its SHA-256 hash is stored), then set Vercel env vars `VITE_DEMO_KEY_SUPPORT_BOT`, `VITE_DEMO_KEY_AR_ASSISTANT`, `VITE_DEMO_KEY_VENTUREXR_TUTOR` and redeploy. Revoke: `... admin revoke <key_id>`; list: `... admin list`. Each app is limited to `rate_limit_per_min` (config) → 429 + `Retry-After`.
- **Semantic cache (T-05.05):** a repeat question in the same app (similarity ≥ `cache.threshold`, younger than `cache.ttl_hours`) returns the saved answer at ~0 cost; `trace.cache` shows hit/similarity. Files, personal data, high-risk and time-sensitive requests bypass it; only confident answers are stored. Re-ingesting an app's docs clears its cache. Needs migration 007.
- Live: https://frontend-swart-xi-44.vercel.app

## Third-party disclosures
Full list of APIs, models and datasets will be added here (hackathon rule). So far: FastAPI, Uvicorn, pytest, Ruff, httpx2, Pydantic, pydantic-settings, PyYAML, pytest-asyncio, asyncpg, LangGraph, py3langid (language detect), NumPy (open-source libraries). APIs: Google Gemini API, Groq API, OpenRouter API (free fallback models when a main model fails: Google Gemma 4 `gemma-4-26b-a4b-it`, `gemma-4-31b-it`; NVIDIA Nemotron `nemotron-3-ultra-550b-a55b`, `nemotron-3.5-super-vl`; all `:free` variants), Tavily Search API (web search tool). NVIDIA NIM API catalog (D67: small tier `nvidia/nemotron-3.5-lightning-30b-a3b`; fallbacks `nvidia/nemotron-3-ultra-550b-a55b`, `nvidia/nemotron-3.5-super-vl-120b-a12b`). Cloudflare Workers AI API (D67 fallbacks: Meta Llama 4 Scout `@cf/meta/llama-4-scout-17b-16e-instruct`, Mistral `@cf/mistralai/mistral-small-3.1-24b-instruct`, Meta Llama `@cf/meta/llama-3.3-70b-instruct-fp8-fast`). OpenRouter `nvidia/nemotron-3.5-lightning:free` (small-tier last fallback). Libraries: SymPy (calculator tool), tzdata (timezone data for the clock tool), python-docx (DOCX text extraction for uploads; MIT), Pillow (image cleaning: type check, resize, EXIF strip; MIT-CMU licence), PyMuPDF + PyMuPDF4LLM (PDF parsing for RAG ingestion; AGPL-3.0, pulls in ONNX Runtime), tiktoken (token counting for chunk sizes), ONNX Runtime + Hugging Face tokenizers (local re-ranker). APIs: Cohere Rerank API (`rerank-v5.0-fast`, main RAG re-ranker; trial key). Models: `cross-encoder/ms-marco-MiniLM-L6-v2` as ONNX int8 from `Xenova/ms-marco-MiniLM-L-6-v2` (local fallback re-ranker, Apache-2.0). Model: Gemini `gemini-embedding-2` (RAG embeddings). Model: Groq `qwen/qwen3.8-27b` (training labels only: stand-in for the medium tier when gpt-oss-20b was out of daily quota, D77). Model: Groq `whisper-large-v3-turbo` (speech-to-text for audio input). Tool: FFmpeg (audio conversion to 16 kHz mono WAV; LGPL/GPL binary in the Docker image, called as a separate program). Docker images: pgvector/pgvector (Postgres + pgvector), python:3.12-slim (backend base image, Debian), uv (Astral, installs deps in the build stage only). Frontend: React, Vite, TypeScript, Vitest (tests), Tailwind CSS, tailwind-merge (class helper, MIT), React Flow `@xyflow/react` (plan graph, MIT), Recharts (benchmark charts, MIT), Motion `motion` (animations, MIT). UI redesign (T-08.09): BoardUI (boardui.com, free plan only: components, typography and colour tokens copied into `frontend/src/components`, `frontend/src/styles`, `frontend/src/utils` by its CLI; no Pro items), React Aria Components `react-aria-components` (Adobe, Apache-2.0; BoardUI's base), Remix Icon `@remixicon/react` (icons, Remix Icon License 1.0), Hairline `@lucasmarkes/hairline` (isometric empty-state figures, MIT), Inter font via `@fontsource-variable/inter` (SIL OFL 1.1). Browser Web Speech API (live voice typing in Chrome/Edge; the browser vendor's own speech service, not ours). Hosting: Render, Vercel, Neon. Training only (separate `training/` project, not in the backend image): PyTorch, Hugging Face Transformers, safetensors, ONNX (export; the backend runs the classifier with ONNX Runtime); model `answerdotai/ModernBERT-base` (Apache-2.0, fine-tuned locally for the estimator, T-07.02; served as ONNX int8, T-07.03). Training items: more rows from MMLU (cais/mmlu, MIT) and GSM8K (openai/gsm8k, MIT), see `training/scripts/build_extra_items.py`. Knowledge base: own sample docs for all three apps in `backend/kb/` (CC BY 4.0, labelled sample; fictional products and company; own health pages reference WHO / Red Cross guidance without copying text), plus 2 real pages adapted from public-domain US government sources: CDC NIOSH "Heat-related Illnesses" and FDA "Where and How to Dispose of Unused Medicines". Per-file sources and licences: `backend/kb/SOURCES.md`.
