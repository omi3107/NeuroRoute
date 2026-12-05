# SPEC-09 — Ship (Docker, deploy, README, demo)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §9 step 5, §10b (D6, D16, D27), CLAUDE.md rules
> Depends on: everything that is built by submission time. The early minimal deploy is in SPEC-00.

## Problem Statement

Nothing can change after 6 Dec. Judges need a link that works, a README that explains the system and proves the claims, a full disclosure of every third-party API/model/dataset (hackathon rule), and a demo video in case the live server is asleep. These are easy to forget until the last hour.

## Solution

- A final **Docker image** with the ONNX re-ranker and the fine-tuned classifier baked in (no downloads at boot).
- **Final deploy** of backend (HF Spaces), DB (Neon) and frontend (Vercel), plus a **warm-up** routine before judging.
- A **README** with Mermaid diagrams (main flow, re-plan loop, 3 example paths), real eval numbers, setup steps, and the **disclosure table**.
- A **demo script and video**.

## User Stories

1. As a judge, I want a live link that answers within seconds, so that I can try it myself.
2. As a judge, I want a README that explains the problem, the design and the results in one read, so that I can score quickly.
3. As a judge, I want Mermaid diagrams of the flow, the re-plan loop and three example paths, so that the architecture is clear.
4. As a judge, I want the headline numbers (cost saved, accuracy kept, latency) with the chart, taken from the eval harness, so that claims are proven.
5. As a judge, I want a table of every third-party API, model and dataset with licence/terms, so that the rules are followed.
6. As a judge, I want a short demo video (easy → moderate → high-risk → benchmark chart), so that I see it even if the server sleeps.
7. As a judge, I want run-it-yourself steps (`.env.example`, Docker Compose, uv commands), so that I can reproduce it.
8. As the developer, I want a Docker image that bakes in model files (ONNX re-ranker, ONNX classifier), so that cold boot is fast (§10b).
9. As the developer, I want the image to run within HF Spaces' free-tier RAM, verified by a real deploy, so that the demo doesn't crash.
10. As the developer, I want a warm-up script that hits `/health` and a few cheap requests before judging, so that the first judge request isn't a 30 s cold start.
11. As the developer, I want the knowledge base ingested into the production Neon DB with a checked script, so that RAG works live.
12. As the developer, I want demo app keys created in production and set in Vercel env, so that the frontend works out of the box.
13. As the developer, I want a final smoke checklist (health, 3 demo prompts, upload, benchmark page) run on the live URLs, so that I know it works before submission.
14. As the developer, I want pitch wording that frames SpectoV's gaps as assumptions ("AI teams like yours face X"), so that the tone is right (CLAUDE.md).
15. As the developer, I want claims marked "designed" vs "measured" correctly, so that nothing is over-claimed (REVIEW §4).
16. As the developer, I want a "known limits" section (free-tier limits, shadow cost is an estimate, confidence calibration status), so that the README is honest.
17. As the developer, I want the repo pushed public only when the user says, so that the commit rule holds.

## Implementation Decisions

- **Image:** multi-stage Dockerfile; uv-installed deps; model files copied in at build time; non-root user; port per HF Spaces convention; no secrets in the image.
- **Deploy (D16):** HF Spaces Docker backend; Neon Postgres (Mumbai, else Singapore); Vercel frontend. Secrets set in each host's dashboard.
- **Warm-up:** small script/CLI and a note in the demo checklist; optionally an HF Spaces-friendly keep-alive before the judging window.
- **README sections:** what/why, demo link + video, architecture (Mermaid), how routing works, results (from SPEC-06 report), run locally, tests, disclosure table, known limits, glossary.
- **Disclosure table:** Gemini (Flash-Lite, Flash, embeddings), Groq (GPT-OSS 20B/120B, Whisper), OpenRouter models used, Tavily, Cohere Rerank (`rerank-v5.0-fast`), MiniLM-L6 ONNX, ModernBERT-base, datasets (GSM8K, MMLU, others), public KB sources, Neon, HF Spaces, Vercel, and main libraries.
- **Demo video:** scripted, ~3–5 min, screen recording of the live or local app.

## Testing Decisions

- Docker image build + container start + `/health` + full pytest suite inside the container (fake clients) as the build check.
- Manual live smoke checklist (story 13) recorded with results in the docs.
- **Prior art:** SPEC-00 early deploy and Dockerfile.

## Out of Scope

- Kubernetes, autoscaling setup, custom domain, paid hosting.

## Further Notes

- REVIEW §5: reserve the last ~4 h before submission for README, disclosures, video and warm-up. No new features on 6 Dec.
- If hosting fails, fallback is local Docker + recorded video (record the decision in APPROACH-02 §10).

## Glossary

- **Docker image / container:** a packaged app with everything it needs / a running copy of it.
- **Multi-stage build:** a Dockerfile that builds in one stage and copies only the result into a small final image.
- **Warm-up:** sending requests to wake a sleeping free server before people use it.
- **Mermaid:** text-based diagrams that GitHub draws as pictures.
- **Disclosure:** listing every outside service, model and dataset used.
