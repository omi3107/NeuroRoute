# SPEC-05 — Gateway hardening (apps, keys, limits, cache, fallback)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [0], [4], [7] (D3, D9, D18)
> Depends on: SPEC-01. Semantic cache needs the `Embedder` from SPEC-03.

## Problem Statement

A *shared* gateway must serve several apps safely: each app has different quality and cost needs, one noisy app must not starve the others, unknown callers must be blocked, and free-tier providers often time out or return 429. Repeated questions should not pay twice.

## Solution

- **App profiles** (quality bar, cost cap, latency target, safety level) applied to every request.
- **Per-app API keys** (hashed in Postgres) and **per-app rate limits** (Postgres counter table, fixed window).
- **Input limits** per type (D18).
- **Semantic cache** in pgvector: a near-identical earlier question returns the saved answer instantly.
- **Provider fallback chain** per model role (e.g. Groq → OpenRouter), on timeout, 429 or error.

## User Stories

1. As SpectoV's platform owner, I want each app to call with its own API key, so that I know who sent what and can revoke one app.
2. As the platform owner, I want unknown or missing keys rejected with 401, so that the gateway isn't open to the internet.
3. As the platform owner, I want each app limited to N requests per minute, with 429 + `Retry-After` beyond it, so that one app can't use up all free quota.
4. As the kids' tutor team, I want a strict safety level and higher confidence bar for my app, so that children get careful answers.
5. As the support-bot team, I want a lower cost cap and latency target, so that my bot stays cheap and fast.
6. As an app developer, I want the app profile's limits to act as a safety net even in Auto mode, so that no request blows the app's budget.
7. As an end user, I want an instant answer to a question that was just asked, so that I don't wait.
8. As the developer, I want the cache to match only by meaning within the same app and above a strict similarity threshold, so that wrong near-matches are rare.
9. As the developer, I want cache entries only stored for answers that passed the confidence threshold and were not low-confidence, so that bad answers aren't repeated.
10. As the developer, I want high-risk requests, requests with files, and time-sensitive requests (clock/web) to bypass the cache, so that cached answers are never stale or unsafe.
11. As the developer, I want a cache hit to appear in the trace (`cache_hit`, similarity, original request id, ~0 cost), so that savings are measurable.
12. As the developer, I want each model role to have an ordered fallback list in config, so that a 429 on Groq moves to OpenRouter automatically.
13. As the developer, I want a fallback recorded in the trace with the reason (timeout/429/error), so that reliability is visible.
14. As the developer, I want a short cool-down for a provider that returned 429, so that we don't hammer it.
15. As the developer, I want input size limits per type (text chars, image MB, audio seconds, document MB/pages, code lines) in config, so that abuse and cost spikes are blocked (D18).
16. As the developer, I want an admin CLI to create/revoke app keys and print a new key once, so that keys are never stored in plain text.
17. As the frontend, I want a demo key per app usable from the UI's app switcher, so that the demo shows the three apps.
18. As a judge, I want to see two apps give different paths for the same question, so that the "shared gateway" story is clear.

## Implementation Decisions

- **Auth:** `Authorization: Bearer <key>` (or `X-API-Key`). Keys stored as SHA-256 hashes with app id and active flag. The resolved `app_id` replaces the body field from SPEC-01.
- **Rate limit:** `rate_limits(app_id, window_start, count)` upsert-increment in one SQL statement; fixed one-minute window; limit from app profile.
- **App profile application:** in the planner (cost cap, quality bar → threshold, latency target) and in the confidence threshold lookup.
- **Semantic cache:** `semantic_cache(app_id, embedding, normalized_text, answer, confidence, created_at, request_id)`; lookup by cosine similarity ≥ config threshold (e.g. 0.95) within app; TTL in config. Runs before the estimator; skip rules evaluated from cheap normalizer flags + rule keywords.
- **Fallback chain:** a wrapper `ModelClient` built by the registry from config: tries providers in order on `Timeout`/`RateLimited`/`ProviderError`; in-process cool-down map is acceptable (best effort; stateless correctness doesn't depend on it).
- **Limits:** enforced in the normalizer layer, returning 413/422 with a clear message.

## Testing Decisions

- API-level tests (fake registry + Docker DB): no key → 401; revoked key → 401; N+1 requests → 429; repeated question → cache hit with ~0 cost; high-risk question never cached; fake Groq 429 → OpenRouter fake answers and trace shows fallback.
- Per-module tests: fallback wrapper order and cool-down; cache skip rules.
- **Prior art:** SPEC-01 API tests.

## Out of Scope

- Redis or any other store (D9). Sliding-window or token-bucket limiting. Billing. OAuth.
- A UI for key management (CLI only).

## Further Notes

- REVIEW §5 notes the cache's wrong-answer risk; the strict threshold + skip rules are the mitigation.

## Glossary

- **API key:** a secret string an app sends to prove who it is.
- **Hash:** a one-way scramble; we store this so leaked DB rows don't leak keys.
- **Rate limit / 429:** max calls per time window; 429 is the "too many requests" error.
- **Semantic cache:** reusing answers for questions that mean the same.
- **Fallback chain:** ordered list of backup providers.
- **Cool-down:** a short pause before trying a provider that just failed.
