# SPEC-00 — Foundation

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: `docs/approach/APPROACH-02.md` (D9, D16, D19, D21, D22, D24, D25, §2, §10b)

## Problem Statement

There is no code yet. Every later feature (routing, RAG, eval, UI) needs the same base: a project layout, one place for config, one way to talk to AI providers, a database, an API server, and a working deploy. If these are built ad hoc per feature, they will clash. If the deploy is first tried on the last day, free-tier hosting problems (RAM, sleep, cold boot) will appear when there is no time left to fix them.

## Solution

A small, boring, solid base that every other spec builds on:
- a monorepo with fixed top-level areas,
- a YAML config that holds models, prices, thresholds and app profiles (config, not code),
- one `ModelClient` interface behind a **provider registry**, with fake clients for tests,
- a Postgres + pgvector schema for traces, requests, RAG, cache, rate limits and eval results,
- a FastAPI app with a health check,
- an early, minimal end-to-end deploy (backend on HF Spaces, Neon Postgres, "hello" frontend on Vercel) on day 1.

## User Stories

1. As the developer, I want one monorepo with `backend/`, `frontend/`, `eval/`, `training/`, `docs/`, so that every part has an obvious home.
2. As the developer, I want a uv project pinned to Python 3.12, so that the system Python 3.15 is never touched (D21).
3. As the developer, I want one command to install dependencies and one to run tests, so that each ticket can be verified quickly.
4. As the developer, I want all models, tiers, providers and prices in one YAML file, so that adding a model is a config change, not a code change.
5. As the developer, I want confidence thresholds and Auto-mode budgets in YAML, so that tuning (D14) does not need code edits.
6. As the developer, I want app profiles (AR assistant, VentureXR tutor, support bot) in YAML with quality bar, cost cap, latency target and safety level, so that the gateway can treat each app differently.
7. As the developer, I want config validated at startup with clear errors, so that a typo in YAML fails fast instead of mid-request.
8. As the developer, I want one `ModelClient` interface (generate text, with optional images; returns text, tokens in/out, latency, provider, model id), so that Gemini, Groq and OpenRouter look the same to the rest of the code.
9. As the developer, I want a provider registry that hands out clients by role (tier/skill, embedder, re-ranker, search, speech-to-text), so that tests can swap every outside service with a fake in one place.
10. As the developer, I want fake clients with scripted replies, token counts and failures (timeout, 429), so that tests never spend free-tier quota (D25).
11. As the developer, I want a shadow-cost function (tokens × published paid price from YAML), so that every call has a cost labelled as an estimate (D19).
12. As the developer, I want each real client to have a timeout and one retry, so that one slow provider does not hang a request.
13. As the developer, I want the Postgres schema created by a repeatable migration script, so that local Docker DB, test DB and Neon all match.
14. As the developer, I want tables for requests, traces (JSONB steps), documents/chunks (vector + full-text), semantic cache, rate-limit counters, API keys and eval results, so that every later spec has its storage ready (D9).
15. As the developer, I want a local Postgres + pgvector container via Docker Compose, so that I can run tests and the app offline.
16. As the developer, I want a FastAPI app with `GET /health` that reports app version, config loaded and DB reachable, so that deploys and warm-ups can be checked.
17. As the developer, I want structured JSON logs with a request id, so that I can follow one request through the logs.
18. As the developer, I want `.env.example` listing every key name (Gemini, Groq, OpenRouter, Tavily, HF, Neon URL) and `.env` gitignored, so that keys are never committed.
19. As the developer, I want `git init` with a sane `.gitignore` in the first ticket, so that each ticket can end with a local commit.
20. As the developer, I want a minimal Dockerfile for the backend, so that the same image runs locally and on HF Spaces.
21. As the developer, I want the backend deployed to HF Spaces (Docker) talking to Neon (Mumbai or Singapore) on day 1, so that RAM, sleep and cold-boot problems show up early (§10b).
22. As the developer, I want a "hello" Vite frontend on Vercel that calls `/health` on the deployed backend, so that CORS and env config are proven early.
23. As the developer, I want CORS allowed only for the Vercel domain and localhost, so that the API is not open to every site.
24. As a judge, I want the code layout to be clean and modular, so that the Technical score reflects good engineering.

## Implementation Decisions

- **Layout (D24):** monorepo with `backend/` (FastAPI app, pipeline stages, providers, storage), `frontend/` (React app, SPEC-08), `eval/` (SPEC-06), `training/` (SPEC-07), `docs/`.
- **Python:** uv + Python 3.12 (D21). pytest. Ruff for lint/format.
- **Config module:** loads one YAML (plus env vars for secrets), validates with Pydantic models, exposes typed objects: `models` (id, provider, tier, skill, family, price per 1M tokens in/out), `tiers` (small = Gemini Flash-Lite, medium = Groq GPT-OSS 20B, large = Groq GPT-OSS 120B; D11), `fallbacks` per role, `thresholds` per risk level, `auto_budget` rules, `apps` (profiles), `limits` (input sizes, D18). Config is read once at startup and is read-only.
- **ModelClient interface:** one async method to generate (messages, optional images, max tokens, temperature, timeout) returning a result object: text, tokens in, tokens out, latency ms, provider, model id, optional logprobs. Errors map to a small set of typed errors: `Timeout`, `RateLimited`, `ProviderError`. This shape is the contract all specs use.
- **Other provider roles** (same registry, own small interfaces): `Embedder`, `Reranker`, `WebSearch`, `SpeechToText`. Their real clients are built in the specs that need them; the interfaces and fakes are defined here or in that spec.
- **Provider registry:** the single test seam. The app builds the registry from config + env at startup; tests build it from fakes. Nothing else in the code creates provider clients directly.
- **Shadow cost (D19):** a pure function of model id + tokens using YAML prices. Always labelled "estimated".
- **Database (D9):** Postgres + pgvector. Migrations as plain SQL files applied in order by a tiny runner (no ORM required; async driver e.g. psycopg/asyncpg). Tables: `requests`, `traces` (JSONB steps), `documents`, `chunks` (embedding vector, tsvector, metadata JSONB, parent id), `semantic_cache`, `rate_limits`, `api_keys` (hashed), `eval_runs`, `eval_results`. Embedding dimension set from the Gemini embedding model config.
- **API skeleton:** FastAPI app factory that takes config + registry + DB pool (so tests inject fakes). `GET /health`.
- **Early deploy:** HF Spaces Docker backend, Neon Postgres (Mumbai, else Singapore), Vercel static frontend "hello" page that shows `/health`. Secrets set in each host's settings, never in the repo.
- **Git:** `git init` + `.gitignore` (`.env`, caches, model weights, `node_modules`) in the first ticket. One local commit per ticket; no push unless the user says.

## Testing Decisions

- **Good tests** check behaviour through public interfaces (config loader, registry, cost function, `/health`), not internals.
- **Seam:** the provider registry. Tests build an app with fake clients only (D25).
- **DB:** tests run against a throwaway local Docker Postgres + pgvector (chosen with the user, 4 Dec). A test fixture applies migrations to a fresh database per test session.
- **Tested here:** config validation (good file loads, bad file fails with a clear message), shadow cost maths, fake clients (scripted reply, timeout, 429), migrations apply cleanly twice (idempotent runner), `/health` via FastAPI's test client.
- **Prior art:** none yet; this spec sets the pattern every later spec copies.

## Out of Scope

- Any routing logic (SPEC-01), RAG (SPEC-03), real tool/search clients (SPEC-02), per-app keys and rate-limit logic (SPEC-05), final Docker image with baked models and final deploy (SPEC-09).
- Kubernetes, Redis, a separate vector DB (D9).

## Further Notes

- §10b risks are unverified until the early deploy runs. If HF Spaces fights back, the fallback is local Docker + recorded demo (REVIEW §5); record the outcome in APPROACH-02.
- Real-client smoke checks (one real call per provider) are manual, not part of pytest.

## Glossary

- **Monorepo:** one Git repo holding several parts (backend, frontend…).
- **uv:** a fast Python package and version manager.
- **Pydantic:** Python library that checks data has the right shape and types.
- **Provider registry:** one object that hands out the right client for each job; the place tests swap in fakes.
- **Fake client:** a pretend provider that returns scripted answers, used in tests.
- **Migration:** a SQL script that creates or changes database tables, applied in order.
- **CORS:** browser rule for which websites may call an API.
- **Shadow cost:** what a call *would* cost at paid prices, from real token counts.
