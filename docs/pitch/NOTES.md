# Pitch deck notes (SNH'26)

Files: `NeuroRoute-SNH26.pptx` (12 slides, speaker notes on every slide), `NeuroRoute-SNH26.pdf` (export), `build-deck.js` (pptxgenjs generator; run with `node build-deck.js <out.pptx>` where pptxgenjs is installed).

## SNH'26 PPT rules (snh.hiringspectov.com/submission/format/, read 7 Dec 2026)
- Five sections, in order: 01 Basic Information · 02 Problem & Context · 03 Solution Overview · 04 Track-specific guidance · 05 Impact & Demo Summary.
- 01: full name, track, Project ID, project title. 02: problem, target users, why it matters, mapped challenge. 03: architecture/workflow diagram, key technologies, what was built during the hackathon. 05: expected impact, differentiators, demo flow overview.
- 04 (AI track): models, provider, datasets, token usage for 2–3 scenarios, latency, GPU/VRAM, RAG/agent pipeline.
- No slide limit, template, file type or naming rule. Submitted as a **Google Drive link** (PDF or presentation, "anyone with the link can view"). Demo video max 5 min.
- Deadline was 6 Dec 2026; changes after may not be permitted unless SpectoV announces it.

## Slide map
1 Basic info (title) · 2 Problem & context · 3 Pipeline / solution · 4 What was built + stack · 5 Models & providers · 6 RAG/agent pipeline + datasets · 7 Token usage, latency, hardware · 8 Results (test3) · 9 Estimator results · 10 Impact & differentiators · 11 Demo flow · 12 Close.

## Sources of numbers
- test3 (`eval/results/test3-report/report.md`): 88.8% / $0.000165; always-large 80.8% (fair $0.000279 at gpt-oss-120b price → 41% cheaper); always-small 76.0% / $0.000052; p50/p95 3.6/15.3 s.
- Avg tokens in/out per item: computed from `eval/results/test3.json` (NeuroRoute 930/185, large 139/329, small 112/125).
- Estimator: `eval/results/estimator_compare.json` via README table. Scenario costs: README "Three example paths". RAM 347 MB: README (D80).

## Open
- Project ID shown as "SNH-AI-02" (problem code). If SpectoV issued a separate Project ID, replace it on slide 1.

## Design choices
- Brand: frontend accent is Tailwind blue (`--color-accent-500` = blue-500 `3B82F6`) on dark navy; Arial headings, Calibri body (safe fonts; app uses Inter).
- Dark title/closing, light content slides; one idea per slide; headline states the conclusion; big stat callouts.
