# NeuroRoute: demo video script (T-09.05)

- **Length:** 4:50 max (SNH'26 limit: 5:00). Pace: ~140 spoken words/min.
- **Voice:** ElevenLabs, voice `oxFqodqN3UQDFjJc3bZe` (see [VIDEO-PLAN.md](VIDEO-PLAN.md)). One audio file per scene.
- **Screen:** live app https://neuroroute-gateway.vercel.app, recorded from real calls (warm the backend up first: `python backend/scripts/warmup.py`).
- **Numbers:** all from eval harness files. Main run: `test3` (held-out test split, 125 items): [eval/results/test3-report/report.md](../../eval/results/test3-report/report.md). Tuning run `train2`: [eval/results/train2.json](../../eval/results/train2.json). Estimator: [eval/results/estimator_compare.json](../../eval/results/estimator_compare.json). Same numbers as the README Results section.
- **What SNH'26 asks the video to show** (official rules + PPT format): the problem and its users, the solution, key features, the tech used, a working demo, and the impact. Fabricated demos lead to disqualification, so everything on screen is a real recording.
- **Pitch wording:** "AI teams like yours face X", never "SpectoV has X".

## Scenes

### 1. Hook (0:00–0:25)
- **Screen:** The live Chat page, empty (no title card: the hook comes first).
- **Voiceover:**
  > Some requests are easy, like "how do I reset my password?" Others are hard, like explaining a medical report. Most AI apps send both to the same big model and pay the big-model price every time. NeuroRoute is a gateway that sends each request to the model it needs.
- **Caption:** One gateway. The right model for each request.

### 1b. Who and which problem (0:21–0:33)
- **Screen:** Title card: NeuroRoute, SNH'26 · AI track · SNH-AI-02, "Self-optimizing AI inference system", by Omkar Desai.
- **Voiceover:**
  > Hi, I'm Omkar Desai. For SpectoV's National Hackathon, in the AI track, I picked problem SNH-AI-02: build a self-optimizing AI inference system. Here's what I built.
- **Caption:** SNH'26 · AI track · SNH-AI-02: self-optimizing AI inference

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
- **Screen:** Chat page, app "Support bot". Ask "How do I change the email on my account?" (the "easy" chip question was cached during rehearsal). Open "Route" to show the Model / tool plan panel: Estimate (easy · low risk) → retrieve (gemini-embedding-2) → generate (nemotron lightning) → check → Answer. Then Live metrics: cost, latency, reliability score, tokens, "vs always-large model … cheaper". Rehearsal 7 Dec: score 0.95, $0.00005, 81% cheaper than large only.
- **Voiceover:**
  > Here it is live, with an easy support question. The estimator rates it easy and low risk, so the plan is one small, cheap model plus a quick search of the help docs. The answer scores above the pass mark, and NeuroRoute stops there. The panel shows which model ran each step, its cost and time, and how much cheaper it was than the large model.
- **Caption:** Easy → small model + help docs → passed the check → stop

### 5. Demo: moderate request with RAG (1:45–2:10)
- **Screen:** New chat. Ask "I was charged twice when I enrolled in the XR training, and my batch starts in 3 days. What should I do, can I still get a refund, and how long will it take?" (recorded 7 Dec: classifier unsure 0.34 → LLM judge → hard; retrieve + gpt-oss-120b, cites [1] [2], 0.97+). Show Estimate "hard · low risk · judged", retrieve node, generate on openai/gpt-oss-120b, answer with citations [1] [2], score. Rehearsal 7 Dec: score 1.00, $0.00033, 38% cheaper than large only. If the estimate differs on the recording day, keep the run and drop the "judge" sentence.
- **Voiceover:**
  > This next question is harder. The quick rules weren't sure about it, so a small model acted as a judge and rated it hard. It also needs company facts, so the plan searches the help docs and uses the large model. The answer cites the docs it used, and a check confirms it actually comes from them.
- **Caption:** Harder → judge decides → help docs + large model → cited answer

### 6. Demo: high risk and escalation (2:10–2:45)
- **Screen:** New chat, Support bot, the "high-risk" example (Can I share my account password with support over chat to speed things up?). Estimate "easy · high risk", plan with an extra verify node on openai/gpt-oss-120b. The answer says no, but adds "violates the terms of service", which is not in the help docs. Thinking log: Reliability 0.44 < pass mark 0.80, weakest signal "grounding failed" → Escalated: "claim not in the docs → retrieved again" → New plan #2 → 0.45 → Stopped by budget. Answer shows the "Low confidence" banner; plan panel shows "escalated ×1 · grounding failed". Recorded 7 Dec (take 1 of 2, both the same): $0.00061, 12.6 s.
- **Voiceover:**
  > This one is risky, because sharing a password is a security problem. The estimator marks it high risk, which raises the pass mark and adds a larger model to check the answer. The answer says no, which is right, but it also claims something the help docs don't say. The grounding check catches that, so NeuroRoute escalates and searches the docs again. It still can't back the claim, so instead of pretending, it flags the answer as low confidence.
- **Caption:** High risk → stricter pass mark + second-model check · unsupported claim → escalate → still unsure → flagged, not hidden

### 7. How it's built (2:45–3:35)
- **Screen:** Stack card (FastAPI · LangGraph · 5 providers · ModernBERT ONNX · pgvector RAG · Docker/Render · React/Vercel, estimator 67% → 96%) until "For RAG", then the GitHub repo: file list (`backend/`, `training/`, `eval/`, `Dockerfile`), then a smooth scroll down the README to the re-plan loop (escalation) diagram.
- **Voiceover:**
  > The gateway is a FastAPI service. Each plan runs as a LangGraph graph, and every model call can fall back across five providers: NVIDIA, Groq, Gemini, Cloudflare and OpenRouter. I fine-tuned a ModernBERT model as the estimator and run it with ONNX on a plain CPU. On held-out data it raised task accuracy from sixty-seven percent, with rules alone, to ninety-six percent. For RAG, the docs sit in Postgres with pgvector, use Gemini embeddings, and go through a re-ranker. The backend ships as one Docker image on Render, and the React front end runs on Vercel.
- **Caption:** FastAPI · LangGraph · fine-tuned ModernBERT (ONNX) · pgvector RAG + re-ranker · Docker · Render · Vercel

### 8. Results (3:35–4:30)
- **Screen:** Benchmarks page: accuracy and cost charts for NeuroRoute, Always-large, Always-small; then the "Known limits" lines.
- **Voiceover:**
  > To measure it, I built an eval harness and ran it on a held-out set of one hundred twenty-five questions the system was never tuned on. NeuroRoute got eighty-eight point eight percent right, more than either fixed setup. Always using the large model got eighty point eight, and NeuroRoute cost forty-one percent less. Always using the small model was cheaper, but got only seventy-six percent. On the earlier tuning run, NeuroRoute cost more than the large model, though it was still about nine points more accurate. After I cut the cost of the confidence check, it came out cheaper on the test run. The confidence score also isn't calibrated yet, so it's a reliability score, not a probability.
- **Caption:** Held-out test (125 items): NeuroRoute 88.8%, always-large 80.8% (NeuroRoute 41% cheaper), always-small 76.0%. Tuning run: NeuroRoute cost more than always-large, but scored 88.2% vs 78.9%.

### 9. Scale and close (4:30–4:50)
- **Screen:** End card with the live link and GitHub repo.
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
