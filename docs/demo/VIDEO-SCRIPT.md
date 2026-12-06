# NeuroRoute: demo video script (T-09.05)

- **Length:** 4:50 max (SNH'26 limit: 5:00). Pace: ~140 spoken words/min.
- **Voice:** ElevenLabs, voice `oxFqodqN3UQDFjJc3bZe` (see [VIDEO-PLAN.md](VIDEO-PLAN.md)). One audio file per scene.
- **Screen:** live app https://neuroroute-gateway.vercel.app, recorded from real calls (warm the backend up first: `python backend/scripts/warmup.py`).
- **Numbers:** all from eval harness files. Main run: `test3` (held-out test split, 125 items): [eval/results/test3-report/report.md](../../eval/results/test3-report/report.md). Tuning run `train2`: [eval/results/train2.json](../../eval/results/train2.json). Estimator: [eval/results/estimator_compare.json](../../eval/results/estimator_compare.json). Same numbers as the README Results section.
- **What SNH'26 asks the video to show** (official rules + PPT format): the problem and its users, the solution, key features, the tech used, a working demo, and the impact. Fabricated demos lead to disqualification, so everything on screen is a real recording.
- **Pitch wording:** "AI teams like yours face X", never "SpectoV has X".

## Scenes

### 1. Hook (0:00–0:20)
- **Screen:** Title card "NeuroRoute: one AI gateway that pays only for what each request needs". Then the Chat page, empty.
- **Voiceover:**
  > Every AI app sends each request to a model. But "how do I reset my password?" and "explain this medical report" are not the same job. So why pay the same big-model price for both? This is NeuroRoute.
- **Caption:** One gateway. The right model for each request.

### 2. Problem (0:20–0:45)
- **Screen:** README "Why" section, or a simple card with the three apps: AR assistant, kids' tutor, support bot, each with an arrow into one big model.
- **Voiceover:**
  > AI teams like yours often run several products, like an AR assistant, a kids' tutor and a support bot. Each one calls one big model for everything. That wastes money and time. A wrong answer looks just like a right one. And every app rebuilds retries, search and safety on its own.
- **Caption:** Same price for every request · no reliability signal · repeated work in every app

### 3. The idea (0:45–1:05)
- **Screen:** Main-flow Mermaid diagram from the README (input → estimator → planner → executor → confidence → controller).
- **Voiceover:**
  > NeuroRoute is one shared gateway in front of all those apps. For each request it guesses how hard it is, builds a small plan, runs it, checks how reliable the answer is, and only escalates to a bigger model when the check fails.
- **Caption:** Estimate → plan → run → check → stop or escalate

### 4. Demo: easy request (1:05–1:35)
- **Screen:** Chat page, app "support bot". Type "How do I reset my password?". Show the live trace: estimate (easy, low risk), plan graph with one small-model node, score, cost, time, "stopped".
- **Voiceover:**
  > Let's try it live. An easy support question. The estimator says: easy, low risk. So the plan is just one small, cheap model. The confidence check gives it a good score, above the pass mark, so it stops right there. You can see the model, the cost and the time for every step.
- **Caption:** Easy → small model → passed the check → stop

### 5. Demo: moderate request with RAG (1:35–2:05)
- **Screen:** Type "I was charged twice, how long does a refund take?". Show retrieval node, cited answer with [1], grounding check, score.
- **Voiceover:**
  > Now a question that needs company facts. The plan adds a retrieval step. It searches our help docs, and the answer cites its source. Then a grounding check makes sure the answer really comes from those docs, and not from the model's imagination.
- **Caption:** Needs facts → search the docs → answer with citations → grounding check

### 6. Demo: high risk and escalation (2:05–2:40)
- **Screen:** Type "Should I share my password with support?". Show risk: high, the stricter pass mark, second-model verify node. If the score is below the pass mark, show the re-plan step (bigger tier) in the graph. Then the History page with a stored trace.
- **Voiceover:**
  > Now a risky one. Sharing a password is a security risk, so the estimator marks it high risk. High risk means a stricter pass mark and a second model that checks the answer. If the score is too low, NeuroRoute does not just give up. It looks at which check failed and picks a fix: search again, rerun a tool, or move to a bigger model.
- **Caption:** High risk → stricter pass mark → second-model check → escalate if needed

### 7. How it's built (2:40–3:30)
- **Screen:** Re-plan loop diagram, then the "Models and tools" table, then a short pan over the repo (`backend/`, `training/`, `eval/`, `Dockerfile`).
- **Voiceover:**
  > Under the hood, the gateway is a FastAPI service. The plan runs as a LangGraph graph, and every model call has a fallback chain across five providers: NVIDIA, Groq, Gemini, Cloudflare and OpenRouter. The estimator is a ModernBERT model that I fine-tuned and run as ONNX on a plain CPU. On held-out data it lifts task accuracy from sixty-seven percent with rules alone to ninety-six percent. RAG uses Postgres with pgvector, Gemini embeddings and a re-ranker. It all ships as one Docker image on Render, with the React front end on Vercel.
- **Caption:** FastAPI · LangGraph · fine-tuned ModernBERT (ONNX) · pgvector RAG + re-ranker · Docker · Render · Vercel

### 8. Results (3:30–4:25)
- **Screen:** Benchmarks page: accuracy and cost charts for NeuroRoute, Always-large, Always-small; then the "Known limits" lines.
- **Voiceover:**
  > Does it work? I built an eval harness and tested on a held-out set of one hundred twenty-five questions the system never tuned on. NeuroRoute scored eighty-eight point eight percent. Always using the large model scored eighty point eight, and NeuroRoute was forty-one percent cheaper than it. Always using the small model was cheaper, but only seventy-six percent accurate. Now the honest part. On the earlier tuning run, NeuroRoute cost more than the large model. Fixing the confidence check's cost brought it down. And the confidence score is not calibrated yet.
- **Caption:** Held-out test (125 items): 88.8% vs 80.8% always-large (41% cheaper) vs 76.0% always-small

### 9. Scale and close (4:25–4:50)
- **Screen:** Deploy section / per-app API keys and rate limits; end card with the live link and GitHub repo.
- **Voiceover:**
  > Adding a new app is just a new API key, and adding a model is one line of config. Each app gets its own rate limit. NeuroRoute: pay for what each request needs, and know when an answer can be trusted. Thanks for watching.
- **Caption:** Live: neuroroute-gateway.vercel.app · Code + results: GitHub

## Number sources (check before recording)

| Claim in voiceover | Value | Source |
|---|---|---|
| NeuroRoute accuracy, held-out | 88.8% (111/125) | `test3-report/report.md`, README Results |
| Always-large accuracy | 80.8% | same |
| Always-small accuracy | 76.0% | same |
| NeuroRoute 41% cheaper than always-large (at its own model price) | $0.000165 vs fair $0.000279 | same, "Fixed systems at their own model's price" |
| Estimator task accuracy 67% → 96% | 0.673 → 0.965 | `estimator_compare.json`, README |
| Tuning run: NeuroRoute cost more than large | $0.000358 vs $0.000241 | `train2.json`, README |
| Confidence not calibrated | ECE 0.116 (target ≤ 0.10) | `test3-report/report.md` |
