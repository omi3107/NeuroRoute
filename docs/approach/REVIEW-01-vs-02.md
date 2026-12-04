# REVIEW — APPROACH-01 (ChatGPT) vs APPROACH-02 (Claude)

> 4 Dec 2026. Senior-engineer review against the PS, judging weights and the deadline (submit 6 Dec 2026, ~2 days left).
> **Recommendations only.** Nothing here changes APPROACH-01/02 or the decision log. The user decides what to adopt.

**Verified fact that shapes this whole review:** the repo today holds only `CLAUDE.md` and `docs/`. No code, no git repo yet. So every "effort" below is measured against ~2 days of solo build time, starting from zero.

---

## 1. Verdict

**APPROACH-02 stands out.** It is a buildable design; APPROACH-01 is a good concept note.

Why:
- **Concrete.** 02 names the endpoint, data shapes, node list, models, stores, hosting, tests and a build order. 01 stays at "what the stages do".
- **Proof plan.** 02 has an eval harness with 3 fixed baselines and a cost-vs-accuracy chart (§3 [8], D13). PS demands "measurable improvement"; 01 only says "needs validation".
- **Settled decisions.** D1–D28 remove guesswork. 01 has none.
- **UX + scalability + demo** are designed in 02 (§5, §3 [7], D16). 01 doesn't cover them.

Where **01 is sharper**: an escalation loop that *re-plans* the graph (not a fixed ladder), an honest warning that the confidence score isn't calibrated, a cleaner request profile (`task`, `needs_verification`, 0–1 score), and mermaid diagrams. These are worth borrowing (§2).

**Main risk is not the design. It's scope vs time** (§5). 02 + D17 "full scope" is roughly 1–2 weeks of solo work; 2 days are left.

### Scorecard (design quality, 1–5; not what's built)

| Criterion (weight) | 01 | 02 | Note |
|---|---|---|---|
| Technical (25%) | 3 | 5 | 02: modular stages, LangGraph, real RAG pipeline, tests (D25) |
| Innovation (20%) | 4 | 4 | 01: re-plan loop. 02: whole-graph plans, reasons for every decision, two-model agreement, multi-app gateway. Equal on paper; 02 + 01's re-plan idea = 5 |
| Problem/Impact (20%) | 3 | 4 | 02 ties impact to numbers (% cost saved). Both lack proof until the eval runs |
| UX (15%) | 1 | 5 | 01 has no UI design. 02: three-panel chat + live graph + "how it thought" |
| Scalability (10%) | 2 | 4 | 02: stateless API, one Postgres, Docker, provider fallback, config-driven models |
| Demo (10%) | 2 | 4 | 02: easy/medium/high-risk live requests + benchmark chart |
| **Weighted (out of 5)** | **2.70** | **4.40** | |

---

## 2. Ideas from APPROACH-01 worth taking into APPROACH-02

Effort: **S** ≤ 1 h · **M** ≈ 2–4 h · **L** ≥ half a day.

| # | Idea from 01 | Why it helps | Effort | Fits deadline? | Recommendation |
|---|---|---|---|---|---|
| 1 | **`task` type field** in the profile (01 Step 1) | 02's profile has needs_* flags but no single "what kind of job is this" (qa / calc / summarize / code / vision-qa). One field makes plans, trace reasons and eval breakdowns ("savings per task type") much easier to read. 02 already has a `domain` head and `code_task`; this generalises them | S | ✅ | **Adopt.** Produce it from rules first; classifier head later if time |
| 2 | **`needs_verification` flag** (01 Step 1) | 02 decides "add verifier" inside the planner from risk. An explicit flag in the profile makes the reason visible ("verification needed: medical + numbers") and lets rules set it directly | S | ✅ | **Adopt.** Derived from risk + task, not a new model head |
| 3 | **0–1 complexity score** next to the label (01 Step 2) | Labels alone hide "how sure". A score lets the planner use a cut-off you can tune from data (fits D14), gives a nicer chart (score vs. tier chosen), and comes for free from classifier probabilities (e.g. `0·p(easy) + 0.5·p(med) + 1·p(hard)`) | S | ✅ | **Adopt.** Keep the label for display; route on the score |
| 4 | **"Modify graph and retry"** — escalation re-plans instead of a fixed ladder (01 §6 diagram) | Strongest innovation point. 02's ladder (§3 [6]) always climbs small → medium → +retrieval → large → +verifier, even when the failure has a clear cause. Smarter: **the failed signal picks the fix** — grounding failed → add/redo retrieval; tool disagrees → rerun tool + recompute; two models disagree → bigger tier; verifier flags missing evidence → web search. Cheaper *and* easier to explain ("escalated because the claim wasn't in the docs") | M (rule table: failed signal → next plan step; ladder as default fallback) | ✅ in the rule-table form. ❌ for an LLM that re-plans freely | **Adopt the rule-table version.** Big Innovation + Demo win for ~3 h |
| 5 | **Performance-based model selection** (01 intro) | Choosing tiers from measured results is real "self-optimizing" — the PS title | Online learning (bandit): L. **Offline version:** after the eval run on the train split, store a table "task × difficulty → cheapest tier that met the quality bar" and let the planner read it: M | Offline ✅ / online ❌ | **Adopt offline version only**, and only after the eval harness works. Same data as D14, so little extra cost. Gives the pitch line "routing table learned from our own benchmarks" |
| 6 | **"Confidence is not calibrated until validated"** warning (01 Step 5) | Honest, and judges with ML background will ask. 02 tunes thresholds (D14) but never says the 0–1 score isn't a true probability | S (wording) / M (calibration plot: predicted confidence vs actual accuracy, per bucket) | ✅ | **Adopt the wording now; add the plot** to the Benchmarks page if the eval runs in time |
| 7 | **"Approved node types only, no arbitrary code"** (01 Step 3) | 02 already does this in practice (fixed node list §3 [3], D15) but never states it as a safety rule. Saying it explicitly scores on reliability/safety | S | ✅ | **Adopt** as a line in 02 §2 principles |
| 8 | **Mermaid diagrams** (01 Steps 3, 6, §6) | GitHub renders them; they look better than ASCII art in the README, and can be reused in pitch slides. 02's flow is ASCII (§3) | S | ✅ | **Adopt** for README + pitch: main flow, escalation loop, 3 example paths |
| 9 | Risk level **Low / Medium / High** (01 Step 1) | 3 levels vs 02's 2 | S to add, but D14 then needs thresholds tuned for 3 groups with less data each | ⚠️ | **Skip for now.** Two levels are easier to tune on a ~300-item set |

**Pick if time is short:** 1, 2, 3, 7, 8 (all S, ~2–3 h total), then 4. Leave 5 and the calibration plot for after the core + eval work.

---

## 3. Ideas already in APPROACH-02 (no action needed)

| Idea in 01 | Where it is in 02 |
|---|---|
| Hybrid estimator: rules + lightweight AI | §3 [2], D2 (rules + fine-tuned classifier + LLM judge) |
| "Complexity alone shouldn't decide the route" (image/data needs) | §3 [2] rules layer (has image → vision, "latest" → web tool) + needs_* flags |
| Request profile with modality / retrieval / tool / risk | §3 [2] Task Profile table |
| Input modalities (text, image, audio, PDF) | §3 [1] normalizer, D4 (+ code) |
| Graph of nodes, planner picks combination | §3 [3] planner + node table |
| Different *pathways*, not just different models | §3 [3] example plans |
| LangGraph executor, per-node latency/cost | §3 [4], D19 (shadow cost) |
| Independent checks, not "are you confident?" | §3 [5], D8 (two-model agreement, grounding, tool agreement, verifier) |
| Budget-aware escalation, stop safely when out of budget | §3 [0] budget / Auto mode, §3 [6] controller, D4 |
| "Explain the uncertainty" when it fails | §3 [6] "low confidence" flag, §2.5–2.6 |
| Retrieve more info as an escalation step | §3 [6] ladder ("add retrieval"), §4 B.5 CRAG |
| Performance monitoring (cost, latency, history) | §3 [7] traces + metrics, §5 right panel |
| Benchmark vs fixed pipeline | §3 [8], D13 |
| PS coverage table | §7 |

---

## 4. Things in APPROACH-01 NOT to take (conflict with settled decisions)

| 01 item | Conflicts with | Why not |
|---|---|---|
| **Python tool** for calculations (Steps 3–4, hard path) | **D15** (no code execution) | Running model-written code needs a sandbox; D15 rejected all of them. sympy covers the calculation need safely |
| **`model_tier: "strong"` inside the profile** (Step 1 JSON) | §2.1 (small blocks, clear jobs), §3 [2]→[3] split | The estimator should describe the request; the *planner* picks the model. Mixing them makes the planner pointless and hurts explainability |
| **Small LLM as *the* classifier on every request** (Step 2B, if read that way) | **D2**, §3 [2] latency target (≈20–40 ms) | An LLM call per request costs ~200 ms + quota. 02 uses the LLM judge only when the classifier is unsure |
| **Only two tiers** (Small + Strong, coverage table) | **D11** (three tiers) | Fewer tiers = less room to show savings. Keep three |
| **Same-model "verify again"** loop (Step 6 diagram, if the same model re-checks) | **D8** (second opinion from a different family) | Same model shares the same blind spots |
| **"Covered" in the coverage table** for things not built | CLAUDE.md rule: every routing claim needs eval numbers | Don't copy this wording into README/pitch. Say "designed" until there's a number |

---

## 5. Deadline-risk notes (suggested cuts — the user decides; decisions unchanged)

Starting point: no code. ~2 days. Solo. Free-tier rate limits. Three hosting services (D16).
**D17 says full scope.** Honest view: full scope will not finish in 2 days. The danger is ending with many half-built features and no working end-to-end demo or eval numbers — which loses Technical, Impact *and* Demo points at once. CLAUDE.md already says "finish the core end to end first", so the cuts below follow that rule.

| Item (decision) | Risk | Suggested cut / simplification |
|---|---|---|
| **Fine-tuned ModernBERT estimator** (D2, D23) | L+: needs labelled data (small-model labelling = many API calls), training, ONNX export for RAM (§10b) | Ship **rules + LLM judge when unsure** first. If time: a tiny classifier on Gemini embeddings (logistic regression, sklearn, minutes to train). Fine-tune only after everything else works |
| **Eval set ≈300 with gold answers** (D13) | L: writing ~180 own items with gold answers takes most of a day | **~100–150 items**, mostly public (GSM8K, MMLU slices) + ~30–40 own SpectoV-style ones. Enough for a credible chart |
| **Benchmark quota** (D13, D20, D8) | 4 systems × N items, and NeuroRoute uses 2+ calls per item (second opinion). Free-tier daily limits may block a full run on day 2 | Start the benchmark run **early on day 2**, cache everything (D20 already). Drop **Fixed C** if quota is tight; A and B tell the story |
| **RAG extras** (D10, §4): contextual chunks, parent–child, query rewriting, CRAG, Ragas | L: contextual chunks = one LLM call per chunk; CRAG adds a loop; Ragas adds a dependency + judge calls | Keep: structure-aware chunks, hybrid search + RRF, re-rank, citations, grounding check. Defer the rest |
| **Re-ranker: HF API + local ONNX fallback** (D27) | M: two code paths, cold starts | Build the **local ONNX re-ranker first** (always works); add HF API on top only if time |
| **Semantic cache** (§3 [0]) | M; adds a wrong-answer risk (near-match ≠ same question) | Defer. Not required by the PS |
| **5 input types** (D4) | Each adds a normalizer + node + tests | Order: text → image (Gemini, cheap) → doc (PyMuPDF) → audio (Whisper) → code. Drop scanned-PDF OCR |
| **UI polish** (D5): React Flow + Framer Motion + chat history | L | Keep chat + "how it thought" strip + React Flow graph + metrics. Drop Framer Motion and saved chat history |
| **3 hosts** (D16) + RAM limits (§10b) | M, and failures appear late | Deploy a "hello" backend + DB + frontend **on day 1**. If it fights back, demo locally via Docker + recorded video |
| **Per-app keys + rate limits** (D18) | S–M | Keep app profiles (they're the gateway story); per-app keys/limits can be one table + one check |
| **Provider fallback across 3+ providers** (§3 [4]) | M | Two providers per tier is enough for the demo |
| **README disclosures + demo video** (CLAUDE.md, D6) | Often forgotten until the last hour | Reserve the last ~4 h of day 2 |

**Suggested 2-day shape (if the user agrees):**
- **Day 1 (4 Dec):** core text path end to end (§9 step 1) with mocked tests → minimal deploy → start eval set.
- **Day 2 (5 Dec):** benchmark run (morning) → minimal UI with live graph → RAG + image/doc → targeted escalation (idea §2.4) → chart.
- **6 Dec (submission day):** README, disclosures, demo video, warm the server. No new features.

---

## 6. Formatting / staleness glitches in APPROACH-02 (for the user to fix)

1. **§3 [7]:** leftover empty table header `| Data | Store | Why |` (+ separator row) above the Postgres paragraph. Delete those two lines.
2. **§10:** blank lines split the decision table before **D19** and before **D27**. Markdown renders 3 tables, and the D19 and D27 parts lose their header. Remove the blank lines.
3. **§6:** "The final picks will be made in round 2." Stale — D11, D27, D28 already settled them.
4. **§3 [8]:** "details in round 2". Stale — D13 settled the eval set.
5. **§10b.3:** mentions Render's sleep, but D16 picked HF Spaces (which also sleeps). Reword to HF Spaces.
6. **§11:** "Next: compare with the existing docs (APPROACH-01…)" — this review does that; update after the user decides.

---

## Glossary

- **Scorecard / weighted score:** each criterion scored 1–5, then multiplied by its judging weight and summed.
- **Request / Task Profile:** the estimator's summary of a request (how hard, how risky, what it needs).
- **Re-plan (modify graph and retry):** on failure, build a *new* plan that targets what went wrong, instead of always taking the next step up a fixed ladder.
- **Escalation ladder:** a fixed order of ever-stronger plans tried one after another.
- **Bandit (online learning):** a method that keeps trying options and shifts toward the ones that work best, while running live.
- **Calibration:** a confidence score is calibrated if, e.g., answers scored 0.8 are right about 80% of the time.
- **Calibration plot (reliability diagram):** chart of predicted confidence vs. real accuracy per bucket; a calibrated score sits on the diagonal.
- **Sandbox:** a locked box for running untrusted code safely.
- **Mermaid:** text-based diagram language that GitHub turns into pictures.
- **Logistic regression:** a very simple, fast classifier; trains in seconds.
- **ONNX:** a file format that runs models fast on CPU without PyTorch.
- **Gold answer:** the known-correct answer an eval item is scored against.
- **Train/test split:** tune on one part of the data, report results on the other, so numbers are honest.
- **Quota / rate limit:** how many calls a free API allows per minute or day.
- **Cold start:** the slow first response while a sleeping server or model wakes up.
