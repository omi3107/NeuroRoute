# SPEC-01 — Core routing pipeline (text)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [0]–[7], §9 step 1 (D2, D4, D8, D11, D14, D19, D29)
> Depends on: SPEC-00.

## Problem Statement

AI teams like SpectoV's often send every request to one fixed model. Easy questions then cost as much as hard ones, and risky questions (medical, money, child safety) get no extra checks. Nobody can see *why* a model was used or what it cost. The PS asks for a system that picks the path per request, checks its own confidence, escalates only when needed, and tracks cost and latency.

## Solution

A text-only, end-to-end pipeline behind `POST /v1/infer` (and a streaming `POST /v1/infer/stream`):

Input → **Normalizer** → **Estimator** (Task Profile) → **Planner** (plan graph + budget) → **Executor** (LangGraph) → **Confidence check** → **Controller** (stop / targeted re-plan / budget stop).

Every step records tokens, shadow cost, milliseconds and a plain-English reason. The full trace is saved to Postgres and streamed live as Server-Sent Events. This is the critical path: once it works, the system is submittable.

## User Stories

1. As an app developer, I want to send `text` + `app_id` to `POST /v1/infer`, so that I get an answer without choosing a model myself.
2. As an app developer, I want the response to hold `answer`, `confidence`, `low_confidence` flag and a `trace`, so that I can show users how sure the system is.
3. As an app developer, I want to pass an optional `budget` (max cost, max ms), so that I can cap spend per request.
4. As an app developer, I want "Auto mode" when I give no budget, so that NeuroRoute picks the cheapest, fastest plan that still meets my app's quality bar.
5. As an app developer, I want a streaming endpoint that sends each stage as an SSE event, so that my UI can show progress live.
6. As an end user, I want easy questions answered fast and cheap by the small model, so that I don't wait for no reason.
7. As an end user, I want hard questions sent to a bigger model, so that I get a good answer.
8. As an end user, I want high-risk questions checked by a second model from a different family, so that dangerous mistakes are less likely (D8).
9. As an end user, I want a "low confidence" warning when the system ran out of budget, so that I know to double-check.
10. As the developer, I want the normalizer to trim, clean Unicode, detect language and mask PII (phone, email, Aadhaar-like numbers) and to set `lang`, `length`, `has_pii`, so that later stages get clean input.
11. As the developer, I want empty or over-long text rejected with a clear 4xx error, so that bad input never reaches a model.
12. As the developer, I want a rules layer in the estimator (~1 ms) that spots calculation, "latest/today", medical/money/child-safety words, code, and summarise requests, so that obvious needs are caught for free.
13. As the developer, I want the estimator to output a Task Profile (`task`, `complexity_score` 0–1, `difficulty`, `risk` low/high, `needs_verification`, `needs_retrieval`, `needs_*` modality flags, `needs_tool`, `estimator_confidence`, `reasons`), so that the planner has one clear input (D29).
14. As the developer, I want an LLM judge (Gemini Flash-Lite) called only when the estimator's confidence is low, so that unclear cases get a better profile without paying on every request (D2).
15. As the developer, I want the estimator behind one interface, so that the fine-tuned classifier (SPEC-07) can replace or join the rules later without touching the planner.
16. As the developer, I want the estimator, when unsure, to choose the safer path and say so in `reasons`, so that quality is protected and the choice is visible.
17. As the developer, I want the planner to build a plan graph only from approved node types (`retrieve`, `vision`, `doc_read`, `tool`, `generate(tier, skill)`, `verify`, `check`), so that it never runs free-form code (§2.7).
18. As the developer, I want the planner to route on `complexity_score` with cut-offs from config, so that cut-offs can be tuned from data (D14).
19. As the developer, I want the planner to read an optional offline routing table (task × complexity → cheapest tier), so that SPEC-06's learned table plugs in later (D29).
20. As the developer, I want each planner choice to carry a reason, so that the UI can explain the path.
21. As the developer, I want the planner to set the budget from the user's budget or from Auto-mode rules (difficulty, risk, app profile), so that every plan has a hard stop.
22. As the developer, I want the executor to run the plan with LangGraph and run independent nodes in parallel, so that latency stays low.
23. As the developer, I want each node to record tokens in/out, shadow cost, ms, provider and model, so that cost/latency tracking is exact per step.
24. As the developer, I want nodes for kinds not built yet (retrieve, vision, tool…) to be registered by their specs later, so that this spec ships with `generate`, `verify` and `check` only and still works end to end.
25. As the developer, I want the confidence check to combine two-model agreement (main signal), verifier score, tool agreement, grounding and logprobs when present into one 0–1 score, so that one number drives the controller (D8).
26. As the developer, I want the second-opinion model to be cheap and from the other family (Gemini ↔ GPT-OSS), and skipped for easy, low-risk requests with clear evidence, so that confidence costs little.
27. As the developer, I want the confidence check to report which signal failed, so that the controller can pick a targeted fix.
28. As the developer, I want the threshold to depend on risk level and app profile, so that risky apps need more certainty.
29. As the developer, I want the controller to stop when confidence ≥ threshold, so that no extra money is spent.
30. As the developer, I want the controller to re-plan from a rule table (grounding failed → redo retrieval; tool disagrees → rerun tool; models disagree → bigger tier; verifier missing evidence → web search; else default ladder small → medium → +retrieval → large → large+verifier), so that escalation fixes the actual cause (D29).
31. As the developer, I want rules whose node isn't available yet (e.g. retrieval before SPEC-03) to fall through to the next ladder step, so that the controller works at every build stage.
32. As the developer, I want the controller to stop at the budget or max-step limit and return the best answer so far with `low_confidence = true`, so that the system never loops forever.
33. As the developer, I want every escalation logged with its reason, so that the trace reads like a story.
34. As the developer, I want each request and its full trace written to Postgres, so that metrics and the UI history have data.
35. As the developer, I want a provider failure (timeout / 429) inside a node to be reported as a node error in the trace, so that SPEC-05's fallback chain can hook in.
36. As a judge, I want to see three example requests (easy, medium, high-risk) take visibly different paths, so that dynamic routing is obvious.

## Implementation Decisions

- **Modules (each a deep module with a small interface):**
  - `Normalizer`: raw request → `NormalizedRequest` (text, extracted content slots for later types, flags). Text cleaner only in this spec; SPEC-04 adds other types behind the same interface.
  - `Estimator`: `NormalizedRequest` → `TaskProfile`. Composed of layers: rules → (optional classifier, SPEC-07) → LLM judge when `estimator_confidence` < config cut-off. Judge output is strict JSON, validated; on parse failure keep the rules profile and add a reason.
  - `Planner`: `TaskProfile` + app profile + budget → `Plan` (list of nodes with edges, budget, reasons). Pure function, no I/O.
  - `Executor`: runs a `Plan` as a LangGraph graph built from a **node registry** (node type → handler). Each handler returns a `StepResult` (output, tokens, cost, ms, provider, error).
  - `ConfidenceChecker`: answer + step results + profile → `Confidence` (score, per-signal values, failed signal or none).
  - `Controller`: confidence + budget used + step count → `Stop` | `Replan(new plan, reason)` | `BudgetStop`. Pure function using the re-plan rule table and the default ladder from config.
  - `Pipeline`: wires the above, emits events, persists the trace.
- **Task Profile fields** exactly as APPROACH-02 §3 [2] (incl. D29 additions). `complexity_score = 0·p(easy) + 0.5·p(medium) + 1·p(hard)` when a classifier exists; rules/judge produce a score directly.
- **Risk:** two levels, low/high (D29: three levels not adopted).
- **Second opinion:** always the other model family (D8, D11). Agreement is judged by a cheap comparison (normalised exact match for short answers; small LLM "same meaning? yes/no" for long ones).
- **Confidence score is a "reliability score", not a probability,** until SPEC-06's calibration plot validates it. Wording in API and UI must say so.
- **API contract:** `POST /v1/infer` body `{app_id, text?, image?, audio?, document?, code?, budget?: {max_cost_usd?, max_ms?}}` (non-text fields accepted only after SPEC-04; until then → 422 "not supported yet"). Response `{request_id, answer, confidence, low_confidence, trace: {profile, plans[], steps[], escalations[], totals: {cost_usd_est, ms, tokens}}}`. `POST /v1/infer/stream` returns `text/event-stream` with events `normalized`, `profile`, `plan`, `node_start`, `node_end`, `confidence`, `escalate`, `final`, `error`. Event payloads are the same objects as in the trace.
- **Auth/rate limits:** `app_id` is trusted in this spec; per-app API keys arrive in SPEC-05.
- **Persistence:** one row in `requests`, one in `traces` (JSONB) per request, written at the end (and on error).
- **Stateless:** nothing kept in memory between requests.

## Testing Decisions

- **Main seam:** API-level tests through the FastAPI test client with a fake provider registry (scripted replies per model) and the local Docker Postgres (agreed with the user, 4 Dec). These prove the whole path: easy → small → stop; disagreement → bigger tier; budget exhausted → `low_confidence`; trace saved.
- **Per-stage tests** for pure modules: normalizer (PII masking, limits), estimator rules (keyword → flags), planner (profile → nodes, reasons, budget), confidence (signal mix → score, failed signal), controller (rule table + ladder + budget stop).
- **SSE test:** stream endpoint emits events in the right order and ends with `final`.
- Only external behaviour is asserted (outputs, events, saved trace), never internal calls.
- **Prior art:** SPEC-00 test fixtures (fake registry, DB fixture).

## Out of Scope

- RAG, tools, multimodal inputs, semantic cache, API keys, rate limits, provider fallback (SPEC-02…05). Fine-tuned classifier (SPEC-07). UI (SPEC-08).
- Online learning / bandits (D29: offline routing table only).

## Further Notes

- Initial thresholds and cut-offs are hand-set in YAML; SPEC-06 tunes them on the train split (D14).
- Keep reasons short and human, e.g. "risk=high (medical keyword) → verifier added".

## Glossary

- **Task Profile:** the estimator's summary of a request: how hard, how risky, what it needs.
- **Plan graph:** the boxes-and-arrows plan the planner builds for one request.
- **Node registry:** a lookup table from node type to the code that runs it; later specs add entries.
- **SSE:** the server pushes a stream of events over one HTTP response.
- **Targeted re-plan:** on failure, the failed signal picks the fix instead of always climbing a fixed ladder.
- **Reliability score:** our 0–1 confidence number; not a true probability until checked with a calibration plot.
