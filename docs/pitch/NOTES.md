# Pitch deck notes (SNH'26)

Files: `NeuroRoute-SNH26.pptx` (15 slides, speaker notes on every slide), `NeuroRoute-SNH26.pdf` (export), `build-deck.js` (pptxgenjs generator; run with `node build-deck.js <out.pptx>` where pptxgenjs is installed).

## SNH'26 PPT format (snh.hiringspectov.com/submission/format/, re-read 7 Dec 2026)
"Build the deck in this order. Section 4 changes with your track. After the five sections, add the checklist for your track."
- 01 Basic Information: Full name · Track Name · Project ID · Project Title
- 02 Problem & Context: Problem statement · Target users / stakeholders · Why this problem matters (business or operational relevance) · Mapped hackathon challenge
- 03 Solution Overview: Solution architecture / workflow diagram · Key technologies / frameworks leveraged · What was built during the hackathon
- 04 Track-specific guidance (AI block): AI approach: GenAI / RAG / Agents / Computer Vision / NLP / Speech / Multimodal etc. · AI-powered components
- 05 Impact & Demo Summary: Expected impact or value (efficiency, productivity, scale, experience) · Key differentiators / innovation · Demo flow overview (what the jury should notice)
- AI track checklist: Models used · Model/provider · Dataset(s), if applicable · Fine-tuning details, if applicable · Training time · Token usage for 2–3 representative scenarios · End-to-end latency · GPU used + VRAM/memory · Embedding / Vector DB details, if applicable · RAG / Agent / Multimodal pipeline details
- No slide limit, template, file type or naming rule. Submitted as a Google Drive link (PDF or presentation, anyone with the link can view). Demo video max 5 min.

## Slide map (15 slides; each block carries the format's exact field label)
1 01 Basic Information · 2 02 Problem statement (re-framed from the official SNH-AI-02 PS) · 3 02 Target users, Why it matters, Mapped challenge (with expected-output checklist) · 4 03 Architecture / workflow · 5 03 What was built + Key technologies · 6 04 AI approach + AI-powered components · 7 05 Expected impact (test3) · 8 05 Differentiators · 9 05 Demo flow (what the jury should notice) · 10 Checklist: Models used, Model/provider · 11 Checklist: Datasets, Fine-tuning details, Training time · 12 Checklist: fine-tune result · 13 Checklist: Token usage, Latency, GPU + VRAM · 14 Checklist: Embedding/Vector DB, RAG/Agent/Multimodal · 15 Close.

## 3D visuals
Isometric PNGs in `img/` (hero layers, fixed pipeline, model tiers, GPU chip, route network), made by `gen-3d.js` (needs `sharp`). Rebuild: `node gen-3d.js` then `node build-deck.js NeuroRoute-SNH26.pptx img`.

## Sources of numbers
- test3 (`eval/results/test3-report/report.md`): 88.8% / $0.000165; always-large 80.8% (fair $0.000279 at gpt-oss-120b price → 41% cheaper); always-small 76.0% / $0.000052; p50/p95 3.6/15.3 s.
- Avg tokens in/out per item: computed from `eval/results/test3.json` (NeuroRoute 930/185, large 139/329, small 112/125).
- Token scenarios (slide 13), NeuroRoute rows of `test3.json`: easy = tiers `[small]` and 0 escalations (95 items, 745/95, $0.000076, p50 2.7 s); high risk = `details.risk == high` (15, 1,248/236, $0.00024, p50 3.9 s); escalated = escalations > 0 (24, 1,709/459, $0.000361, p50 8.0 s).
- Demo flow (slide 9): recorded runs in `docs/demo/VIDEO-SCRIPT.md` scenes 4–8 (7 Dec).
- Estimator: `eval/results/estimator_compare.json` via README table. Scenario costs: README "Three example paths". RAM 347 MB: README (D80).

## Open
- Project ID shown as "SNH-AI-02" (problem code). If SpectoV issued a separate Project ID, replace it on slide 1.

## Design choices
- Brand: frontend accent is Tailwind blue (`--color-accent-500` = blue-500 `3B82F6`) on dark navy; Arial headings, Calibri body (safe fonts; app uses Inter).
- Dark title/closing, light content slides; one idea per slide; headline states the conclusion; big stat callouts.

## Facts added for the checklist
- Fine-tune (`training/models/estimator_v4/metrics.json`, training/README, D73/D76): ModernBERT-base, 5 heads, 459 train rows, fp16, batch 8, max len 256, 9 epochs / 522 steps (best 6), peak 3.8 GB on RTX 3060 Laptop 6 GB; ONNX int8 143 MB. Training time (not logged directly; from file timestamps of the v4 run, `nr_train.cv` writes `results/cv_v4.json` then trains + saves the final model): cv_v4.json first written 20:29:03, last 21:45:28; `models/estimator_v4/*` saved 21:47:09 (6 Dec). Final fit ≈1 min 41 s; whole run ≥78 min.
- Embeddings 768 dims (`backend/config/neuroroute.yaml`); hybrid search + RRF, parent-child chunks (D38).

## Audit vs format + docs (7 Dec, 2nd pass)
Format page re-fetched: unchanged. All 10 AI checklist items labelled. Fixes from the docs:
- Slide 9 demo flow now matches the recorded video (easy = change email, moderate = XR refund on gpt-oss-120b, high risk → grounding-failed escalation, how it's built, results).
- Slide 13 token usage: per-scenario token counts measured on test3 (was cost only).
- Slide 10: helper model, eval judge, Web Speech API rows; ElevenLabs (video voiceover) disclosed.
- Slide 11: medium-tier training labels from Groq qwen3.8-27b (D77).
- Slide 12: 67.3% → 96.5% (README 0.673 / 0.965). Slide 15: GitHub repo link.
- Numbers stay test3 (D88/D89: not re-measured by decision). Training time now on slide 11, derived from file timestamps (see Fine-tune facts).
