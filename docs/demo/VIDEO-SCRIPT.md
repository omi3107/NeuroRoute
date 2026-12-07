# NeuroRoute: demo video script (T-09.05)

- **Length:** 4:50 max (SNH'26 limit: 5:00). Pace: ~140 spoken words/min.
- **Voice:** ElevenLabs, voice `oxFqodqN3UQDFjJc3bZe` (see [VIDEO-PLAN.md](VIDEO-PLAN.md)). One audio file per scene.
- **Screen:** live app https://neuroroute-gateway.vercel.app, recorded from real calls (warm the backend up first: `python backend/scripts/warmup.py`).
- **Numbers:** all from eval harness files. Main run: `test3` (held-out test split, 125 items): [eval/results/test3-report/report.md](../../eval/results/test3-report/report.md). Tuning run `train2`: [eval/results/train2.json](../../eval/results/train2.json). Estimator: [eval/results/estimator_compare.json](../../eval/results/estimator_compare.json). Same numbers as the README Results section.
- **What SNH'26 asks the video to show** (official rules + PPT format): the problem and its users, the solution, key features, the tech used, a working demo, and the impact. Fabricated demos lead to disqualification, so everything on screen is a real recording.
- **Pitch wording:** "AI teams like yours face X", never "SpectoV has X".

## Scenes

### 1. Hook (0:00–0:25)
- **Screen:** Title card "NeuroRoute: one AI gateway that pays only for what each request needs". Then the Chat page, empty.
- **Voiceover:**
  > Some requests are easy, like "how do I reset my password?" Others are hard, like explaining a medical report. Most AI apps send both to the same big model and pay the big-model price every time. NeuroRoute is a gateway that sends each request to the model it needs.
- **Caption:** One gateway. The right model for each request.

### 2. Problem (0:25–0:55)
- **Screen:** README "Why" section, or a simple card with the three apps: AR assistant, kids' tutor, support bot, each with an arrow into one big model.
- **Voiceover:**
  > AI teams like yours often run several products, say an AR assistant, a kids' tutor and a support bot, and each one calls a big model for everything. Simple questions cost too much and wait too long. A wrong answer looks the same as a right one, so nobody knows when to trust it. And each app builds its own retries, document search and safety checks.
- **Caption:** Same price for every request · no reliability signal · repeated work in every app

### 3. The idea (0:55–1:15)
- **Screen:** Main-flow Mermaid diagram from the README (input → estimator → planner → executor → confidence → controller).
- **Voiceover:**
  > NeuroRoute sits in front of all those apps. For each request it estimates how hard it is, builds a small plan, runs it, and scores how reliable the answer is. If the score is too low, it escalates to a stronger plan.
- **Caption:** Estimate → plan → run → check → stop or escalate

### 4. Demo: easy request (1:15–1:45)
- **Screen:** Chat page, app "Support bot". Click the "easy" example chip (How do I reset my password?). Open "Route" to show the Model / tool plan panel: Estimate (easy · low risk) → retrieve (gemini-embedding-2) → generate (nemotron lightning) → check → Answer. Then Live metrics: cost, latency, reliability score, tokens, "vs always-large model … cheaper". Rehearsal 7 Dec: score 0.95, $0.00005, 81% cheaper than large only.
- **Voiceover:**
  > Here it is live, with an easy support question. The estimator rates it easy and low risk, so the plan is one small, cheap model plus a quick search of the help docs. The answer scores above the pass mark, and NeuroRoute stops there. The panel shows which model ran each step, its cost and time, and how much cheaper it was than the large model.
- **Caption:** Easy → small model + help docs → passed the check → stop

### 5. Demo: moderate request with RAG (1:45–2:10)
- **Screen:** New chat. Click the "medium" example chip (charged twice… how long does a refund take?). Show Estimate "hard · low risk · judged", retrieve node, generate on openai/gpt-oss-120b, answer with citations [1] [2], score. Rehearsal 7 Dec: score 1.00, $0.00033, 38% cheaper than large only. If the estimate differs on the recording day, keep the run and drop the "judge" sentence.
- **Voiceover:**
  > This next question is harder. The quick rules weren't sure about it, so a small model acted as a judge and rated it hard. It also needs company facts, so the plan searches the help docs and uses the large model. The answer cites the docs it used, and a check confirms it actually comes from them.
- **Caption:** Harder → judge decides → help docs + large model → cited answer

### 6. Demo: high risk and escalation (2:10–2:45)
- **Screen:** New chat. Click the "high-risk" example chip (share my account password with support?). Show Estimate "easy · high risk" and the extra verify node on openai/gpt-oss-120b; answer says no. Rehearsal 7 Dec: score 1.00, no escalation. Then cut to an escalation run: VentureXR tutor, **Settings → Budget → Custom: $0.005, 20000 ms** (Auto gives easy questions 3 s, so a failing answer can stop at 2× that before its retry finishes). Prompt: "What is the ten-frame used for in the counting lesson?" Expand "How NeuroRoute thought": plan 1 small model → reliability below pass mark ("disagreement") → "Escalated": models disagree → bigger model small → medium → New plan #2 on openai/gpt-oss-20b. Live 7 Dec (Auto budget, before the verify fixes): escalated ×1, $0.00039, 8.6 s, 60% cheaper than large only, but ended as a budget stop at 0.67. Escalation isn't guaranteed: after the fixes, phonics, Raymond, orange-drink and ten-frame (0.89, Custom budget, 7 Dec) all passed first try. Record takes until one shows "escalated" (the voiceover only claims the re-plan, not that it passed): record 2–3 takes and keep one that escalates and passes. **Semantic cache:** a question asked before replays instantly ("cache hit", no plan). Don't rehearse the exact recording questions on the live site, or use a fresh wording.
- **Voiceover:**
  > This one is risky, because sharing a password is a security problem. The estimator marks it high risk, which raises the pass mark and adds a larger model to check the answer. This answer passed. When one fails, NeuroRoute looks at which check failed and picks a fix for it. Here the two models disagreed, so NeuroRoute made a new plan with a bigger model.
- **Caption:** High risk → stricter pass mark + second-model check · failed check → new plan

### 7. How it's built (2:45–3:35)
- **Screen:** Re-plan loop diagram, then the "Models and tools" table, then a short pan over the repo (`backend/`, `training/`, `eval/`, `Dockerfile`).
- **Voiceover:**
  > The gateway is a FastAPI service. Each plan runs as a LangGraph graph, and every model call can fall back across five providers: NVIDIA, Groq, Gemini, Cloudflare and OpenRouter. I fine-tuned a ModernBERT model as the estimator and run it with ONNX on a plain CPU. On held-out data it raised task accuracy from sixty-seven percent, with rules alone, to ninety-six percent. For RAG, the docs sit in Postgres with pgvector, use Gemini embeddings, and go through a re-ranker. The backend ships as one Docker image on Render, and the React front end runs on Vercel.
- **Caption:** FastAPI · LangGraph · fine-tuned ModernBERT (ONNX) · pgvector RAG + re-ranker · Docker · Render · Vercel

### 8. Results (3:35–4:30)
- **Screen:** Benchmarks page: accuracy and cost charts for NeuroRoute, Always-large, Always-small; then the "Known limits" lines.
- **Voiceover:**
  > To measure it, I built an eval harness and ran it on a held-out set of one hundred twenty-five questions the system was never tuned on. NeuroRoute got eighty-eight point eight percent right, more than either fixed setup. Always using the large model got eighty point eight, and NeuroRoute cost forty-one percent less. Always using the small model was cheaper, but got only seventy-six percent. On the earlier tuning run, NeuroRoute cost more than the large model, though it was still about nine points more accurate. After I cut the cost of the confidence check, it came out cheaper on the test run. The confidence score also isn't calibrated yet, so it's a reliability score, not a probability.
- **Caption:** Held-out test (125 items): NeuroRoute 88.8%, always-large 80.8% (NeuroRoute 41% cheaper), always-small 76.0%. Tuning run: NeuroRoute cost more than always-large, but scored 88.2% vs 78.9%.

### 9. Scale and close (4:30–4:50)
- **Screen:** Deploy section / per-app API keys and rate limits; end card with the live link and GitHub repo.
- **Voiceover:**
  > A new app needs only its own API key, which comes with its own rate limit, and adding a model is one entry in a config file. The live demo, the code and every result are linked below. Thanks for watching.
- **Caption:** Live: neuroroute-gateway.vercel.app · Code + results: github.com/omi3107/NeuroRoute

## Number sources (check before recording)

| Claim in voiceover | Value | Source |
|---|---|---|
| NeuroRoute accuracy, held-out | 88.8% (111/125) | `test3-report/report.md`, README Results |
| Always-large accuracy | 80.8% | same |
| Always-small accuracy | 76.0% | same |
| NeuroRoute 41% cheaper than always-large (at its own model price) | $0.000165 vs fair $0.000279 | same, "Fixed systems at their own model's price" |
| Estimator task accuracy 67% → 96% | 0.673 → 0.965 | `estimator_compare.json`, README |
| Tuning run: NeuroRoute cost more than large | $0.000358 vs $0.000241 | `train2.json`, README |
| Tuning run: still ~9 pts more accurate than large | 88.2% vs 78.9% | `train2.json`, README |
| Cost check fix made it cheaper (D84) | cost/item fell 52%, same accuracy | README Results |
| Confidence not calibrated | ECE 0.116 (target ≤ 0.10) | `test3-report/report.md` |
