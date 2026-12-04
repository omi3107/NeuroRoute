# NeuroRoute

Solo entry for SpectoV National Hackathon (SNH'26), AI track, problem SNH-AI-02: a self-optimizing AI inference system.
Goal: top 10 in the track (ideally top 3) → 6-month SpectoV internship.

# Deadlines
- Submission: 6 Dec 2026 (no changes after). Evaluation 7–13 Dec. Results 14 Dec.
- Always keep a working, submittable build. Finish the core end to end first, then add features on top.

# What we're building
- A shared AI gateway that all of SpectoV's apps call (e.g. AR assistant, VentureXR kids' tutor, support bot).
- Required pipeline (from the PS): Input → Complexity Estimator → Model/Tool Graph Generation → Execution → Confidence Check → Escalation/Termination.
- Must demonstrate: ≥3 models/components, dynamic routing, confidence estimation, cost/latency tracking, automatic escalation, measurable improvement over a fixed pipeline.
- Target gaps: production AI efficiency, workflow orchestration, system-wide reliability.
- Scope: ambitious, but each layer must leave the system working.

# Judging weights
Technical 25% · Innovation 20% · Problem/Impact 20% · UX 15% · Scalability 10% · Demo 10%.

# Stack (aligned to SpectoV AI intern JD)
- Python, FastAPI, LangGraph, RAG (chunking, embeddings, vector DB, re-ranking), Hugging Face, Docker, Git.
- Eval set tracking quality, latency and cost; compare against fixed pipelines.
- Design decisions are logged in `docs/approach/APPROACH-02.md` §10 (decision log); open items are in §11. Don't treat anything as decided until §10 says so.

# Docs (source of truth over chat history)
- `docs/research/`: hackathon, SpectoV, and existing routing systems research + sources.
- `docs/approach/`: design approaches. APPROACH-02.md is the latest.
- Record decisions and progress in these docs as they're made.

# Rules
- Hackathon rules: disclose every third-party API, model and dataset in the README. Code must be original work the user can explain.
- Never commit API keys. Keep them in `.env`, which is gitignored, and list them in `.env.example`.
- Every routing claim needs numbers from the eval harness.
- Pitch wording: SpectoV's "gaps" are our assumptions. Say "AI teams like yours face X", not "you have X".

# Working with the user
- The user is a fresher CS student. Explain in short, simple words, and define new terms in a glossary.
