# SNH'26 – Research notes (3 Dec 2026)

## Hackathon facts (from snh.hiringspectov.com)
- Solo entry. Build 1–6 Dec. **Submission deadline 6 Dec.** Eval 7–13 Dec. Results 14 Dec.
- Top 10 per track = ₹10k + internship chance. Top 3 overall = ₹2L / ₹1L / ₹50k.
- Submission may need: GitHub, live demo, demo video, docs, architecture, AI/model details.
- Must be a working build. AI tools allowed. Disclose all 3rd-party APIs/models. Must be able to explain code.

## SpectoV (verified vs guessed)
Verified (LinkedIn + hackathon site):
- Legal name: SpectoVX Assistive Technology Pvt Ltd. HQ Loni, Ghaziabad (UP); also Chennai. ~13 staff.
- Mission: AR/VR assistive tech "for all abilities". Tagline "Bridging Silence, Building Connections".
- Products seen: VentureXR (AR + AI learning for play schools), Sankalp (student training/internships), SNH'26.
- Self-claims (unverified): "Top 10 AR/VR startup", "Microsoft & Nokia ecosystems".
Not found: main site (spectov.in cert expired), funding, founders, tech stack, hardware.
Guess: tagline hints deaf / hard-of-hearing users (sign language, captions). Unconfirmed.

## Existing self-optimizing inference
- Router (predict before): RouteLLM, NotDiamond, Martian, OpenRouter Auto, GPT-5 auto-router.
- Cascade (try cheap, verify, escalate): FrugalGPT, AutoMix.
- Agent/RL orchestrators: xRouter.
- Known gaps: routers break on new data types; many don't beat "best single model" (LLMRouterBench 2026); mostly text-only, rarely pick tools/RAG/vision per query; weak confidence signals.

## Decision (4 Dec): NeuroRoute = shared AI gateway for SpectoV's apps
- One API that all their products (AR assistant, VentureXR tutor, chatbots) call for AI.
- Target gaps: Efficiency (routing, cache, cost/latency tracking), Orchestration (LangGraph per-query graph), Reliability (confidence, verifier, escalation, provider fallback, eval set).
- Match the AI intern JD: Python, FastAPI, LangGraph, RAG (chunk/embed/vector DB/rerank), eval set, Docker, docs.
- The "gaps" come from ChatGPT's analysis and aren't verified. In the pitch, say "AI teams like yours face X", not "you have X".

## Earlier idea direction
NeuroRoute for an AR assistive assistant: text + vision + audio inputs, per-query graph (small model / RAG / vision / verifier), cost+latency dashboard vs fixed pipeline.
