const pptxgen = require("pptxgenjs");
const path = require("path");
const OUT = process.argv[2];

const C = {
  navy: "0B1220", navy2: "16213A", blue: "3B82F6", blueD: "2563EB", ice: "DBEAFE",
  ink: "0F172A", slate: "475569", mute: "94A3B8", line: "E2E8F0", card: "F1F5F9",
  white: "FFFFFF", green: "16A34A", amber: "D97706",
};
const H = "Arial", B = "Calibri";
const W = 13.333;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "NeuroRoute - SNH'26 SNH-AI-02";
pres.author = "Omkar Desai";
pres.theme = { headFontFace: H, bodyFontFace: B };

pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.white },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.55, w: 12.1, h: 0.8,
        fontFace: H, fontSize: 34, bold: true, color: C.ink, valign: "top", align: "left", margin: 0 }, text: "" } },
    { text: { text: "NeuroRoute · SNH'26 · SNH-AI-02", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontFace: B, fontSize: 10, color: C.mute, margin: 0 } } },
  ],
  slideNumber: { x: 12.3, y: 7.0, w: 0.5, h: 0.3, fontFace: B, fontSize: 10, color: C.mute, align: "right" },
});
pres.defineSlideMaster({ title: "DARK", background: { color: C.navy }, objects: [] });

const T = (s, text, o) => s.addText(text, Object.assign({ isTextBox: true, fontFace: B, fontSize: 16, color: C.ink, margin: 0, valign: "top" }, o));
const kicker = (s, t, dark) => T(s, t.toUpperCase(), { x: 0.6, y: 0.2, w: 8, h: 0.3, fontSize: 12, bold: true, color: dark ? "93C5FD" : C.blueD, charSpacing: 2 });
const card = (s, x, y, w, h, fill) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill || C.card }, line: { color: fill || C.card }, rectRadius: 0.12 });
const dot = (s, x, y, n, fill) => { s.addShape(pres.shapes.OVAL, { x, y, w: 0.5, h: 0.5, fill: { color: fill || C.blue }, line: { color: fill || C.blue } });
  T(s, String(n), { x, y, w: 0.5, h: 0.5, align: "center", valign: "middle", bold: true, color: C.white, fontSize: 16, fontFace: H }); };
const content = (sec, title, k) => { const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: sec }); s.addText(title, { placeholder: "title" }); kicker(s, k); return s; };

// ---------- 01 Basic information ----------
pres.addSection({ title: "01 Basic Information" });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: "01 Basic Information" });
kicker(s, "SNH'26 · AI Track · SNH-AI-02", true);
T(s, "NeuroRoute", { x: 0.6, y: 1.5, w: 9, h: 1.2, fontFace: H, fontSize: 66, bold: true, color: C.white });
T(s, "One shared AI gateway that picks the cheapest model-and-tool path that is good enough, checks its own confidence, and escalates only when it has to.",
  { x: 0.6, y: 2.85, w: 8.2, h: 1.2, fontSize: 20, color: "CBD5E1" });
const info = [["Full name", "Omkar Desai"], ["Track", "AI"], ["Project ID", "SNH-AI-02"], ["Project title", "NeuroRoute: Self-Optimizing AI Inference System"]];
info.forEach(([k, v], i) => {
  T(s, k, { x: 0.6, y: 4.55 + i * 0.5, w: 2, h: 0.4, fontSize: 14, color: "93C5FD", bold: true });
  T(s, v, { x: 2.5, y: 4.55 + i * 0.5, w: 6.5, h: 0.4, fontSize: 16, color: C.white });
});
card(s, 9.4, 1.5, 3.3, 4.9, C.navy2);
T(s, [{ text: "88.8%", options: { fontSize: 48, bold: true, color: C.white, fontFace: H, breakLine: true } },
      { text: "accuracy on held-out test", options: { fontSize: 14, color: "CBD5E1", breakLine: true } },
      { text: " ", options: { fontSize: 12, breakLine: true } },
      { text: "41%", options: { fontSize: 48, bold: true, color: "60A5FA", fontFace: H, breakLine: true } },
      { text: "cheaper than always-large", options: { fontSize: 14, color: "CBD5E1" } }],
  { x: 9.7, y: 1.8, w: 2.8, h: 3.4 });
T(s, "neuroroute-gateway.vercel.app", { x: 9.7, y: 5.6, w: 2.9, h: 0.5, fontSize: 13, color: "93C5FD", hyperlink: { url: "https://neuroroute-gateway.vercel.app" } });
s.addNotes("Hi, I'm Omkar Desai. This is NeuroRoute, my solo entry for SNH'26, AI track, problem SNH-AI-02: a self-optimizing AI inference system. In one line: one shared AI gateway that picks the cheapest model-and-tool path that is good enough, checks its own confidence, and escalates only when it has to. Headline result on our held-out test split: 88.8% accuracy, and 41% cheaper than always using the large model. It's live at neuroroute-gateway.vercel.app.");

// ---------- 02 Problem & context ----------
pres.addSection({ title: "02 Problem & Context" });
s = content("02 Problem & Context", "Every request pays the big-model price", "02 · Problem & context");
T(s, "AI teams like yours often run several products (an AR assistant, a kids' tutor, a support bot) that each call one big model for every request.",
  { x: 0.6, y: 1.45, w: 12.1, h: 0.7, fontSize: 18, color: C.slate });
const pains = [
  ["Cost and latency waste", "\"What time is it?\" and \"explain this X-ray report\" pay the same big-model price."],
  ["No reliability signal", "A wrong answer looks exactly like a right one, so nobody knows when to trust it."],
  ["Scattered orchestration", "Each app re-builds retries, RAG, tools and safety on its own."],
];
pains.forEach(([h, b], i) => { const x = 0.6 + i * 4.1; card(s, x, 2.4, 3.8, 2.4); dot(s, x + 0.3, 2.65, i + 1);
  T(s, h, { x: x + 0.3, y: 3.3, w: 3.2, h: 0.45, fontFace: H, fontSize: 18, bold: true });
  T(s, b, { x: x + 0.3, y: 3.8, w: 3.2, h: 0.95, fontSize: 15, color: C.slate }); });
const ctx = [["Target users", "AI/platform teams serving several AI apps, and the people using those apps"],
             ["Why it matters", "Cost, speed and trust decide whether AI features can scale to every request"],
             ["Mapped challenge", "SNH-AI-02: Input → Complexity Estimator → Model/Tool Graph → Execution → Confidence Check → Escalation"]];
ctx.forEach(([h, b], i) => { T(s, h, { x: 0.6, y: 5.1 + i * 0.6, w: 2.4, h: 0.5, bold: true, color: C.blueD, fontSize: 15 });
  T(s, b, { x: 3.0, y: 5.1 + i * 0.6, w: 9.7, h: 0.5, fontSize: 15 }); });
s.addNotes("The problem. AI teams like yours often run several products, say an AR assistant, a kids' tutor and a support bot, and each one calls a big model for everything. Three things go wrong. Simple questions cost too much and wait too long. A wrong answer looks the same as a right one, so nobody knows when to trust it. And each app rebuilds retries, document search, tools and safety on its own. Our target users are the AI platform teams behind those apps. This maps directly to SNH-AI-02's required pipeline: input, complexity estimator, model/tool graph, execution, confidence check, escalation.");

// ---------- 03 Solution overview ----------
pres.addSection({ title: "03 Solution Overview" });
s = content("03 Solution Overview", "One gateway: estimate, plan, run, check, escalate", "03 · Solution overview");
const steps = [["Normalizer", "clean input, limits, PII mask, speech-to-text, OCR"], ["Complexity Estimator", "rules → fine-tuned classifier → LLM judge if unsure"],
  ["Planner", "builds the model/tool graph + budget"], ["Executor", "LangGraph: retrieve, tools, generate, verify"],
  ["Confidence Check", "reliability score 0–1 from many signals"], ["Controller", "stop, re-plan with a fix, or budget stop"]];
steps.forEach(([h, b], i) => { const x = 0.6 + i * 2.06; card(s, x, 1.75, 1.86, 2.3, i === 4 || i === 5 ? C.ice : C.card);
  T(s, String(i + 1).padStart(2, "0"), { x: x + 0.2, y: 1.95, w: 1.5, h: 0.4, fontFace: H, fontSize: 16, bold: true, color: C.blueD });
  T(s, h, { x: x + 0.2, y: 2.35, w: 1.55, h: 0.75, fontFace: H, fontSize: 15, bold: true });
  T(s, b, { x: x + 0.2, y: 3.1, w: 1.55, h: 0.9, fontSize: 12, color: C.slate });
  if (i < 5) s.addShape(pres.shapes.RIGHT_TRIANGLE, { x: x + 1.89, y: 2.8, w: 0.14, h: 0.2, rotate: 90, fill: { color: C.mute }, line: { color: C.mute } }); });
T(s, "↺  weak answer → re-plan with a targeted fix", { x: 8.9, y: 4.15, w: 3.8, h: 0.35, fontSize: 13, bold: true, color: C.blueD, align: "right" });
T(s, "How a weak answer gets fixed", { x: 0.6, y: 4.65, w: 6, h: 0.4, fontFace: H, fontSize: 18, bold: true });
const fixes = [["Grounding failed", "redo retrieval"], ["Tool disagreement", "re-run the tool"], ["Models disagree / non-answer", "bigger tier"], ["Verifier unhappy", "add web search"]];
fixes.forEach(([a, b], i) => { const x = 0.6 + (i % 2) * 4.0, y = 5.15 + Math.floor(i / 2) * 0.55;
  T(s, [{ text: a + "  →  ", options: { bold: true } }, { text: b, options: { color: C.slate } }], { x, y, w: 3.9, h: 0.45, fontSize: 14 }); });
card(s, 8.9, 4.75, 3.8, 1.55, C.navy);
T(s, [{ text: "Pass mark", options: { bold: true, color: "93C5FD", fontSize: 13, breakLine: true } },
      { text: "0.70 low risk · 0.80 high risk", options: { color: C.white, fontSize: 16, bold: true, breakLine: true } },
      { text: "Money budget is a hard limit; time is soft (2× cap). Every stage streams live to the UI.", options: { color: "CBD5E1", fontSize: 12 } }],
  { x: 9.15, y: 4.9, w: 3.35, h: 1.3 });
s.addNotes("NeuroRoute sits in front of all those apps. Each request goes through six stages. The normalizer cleans every input type. The complexity estimator uses keyword rules, then our own fine-tuned classifier, and a small LLM judge only when still unsure. The planner turns that into a model/tool graph with a budget. The executor runs it with LangGraph. The confidence checker combines signals like second-model agreement, verifier grade, tool agreement and grounding into a reliability score. The controller either stops, re-plans with a targeted fix for the signal that failed, or stops on budget. Pass mark is 0.70 for low risk and 0.80 for high risk.");

s = content("03 Solution Overview", "What was built during the hackathon", "03 · Key technologies");
const built = [
  ["Gateway API", "FastAPI, per-app API keys, rate limits, streaming (SSE)"],
  ["Routing pipeline", "LangGraph executor, 3 model tiers, fallback chains across providers"],
  ["Own estimator model", "ModernBERT-base fine-tuned by us, ONNX int8 on CPU"],
  ["RAG", "pgvector search, Cohere re-ranker, citations, grounding check"],
  ["Tools + multimodal", "calculator, clock, web search; image, audio, PDF/DOCX + OCR"],
  ["Eval harness", "300-item eval set, compares vs fixed pipelines"],
];
built.forEach(([h, b], i) => { const col = i % 2, row = Math.floor(i / 2); const x = 0.6 + col * 4.1, y = 1.6 + row * 1.5;
  card(s, x, y, 3.85, 1.3); T(s, h, { x: x + 0.25, y: y + 0.2, w: 3.4, h: 0.4, fontFace: H, fontSize: 16, bold: true });
  T(s, b, { x: x + 0.25, y: y + 0.62, w: 3.4, h: 0.6, fontSize: 13, color: C.slate }); });
card(s, 8.95, 1.6, 3.75, 4.3, C.navy);
T(s, [{ text: "Stack", options: { bold: true, color: "93C5FD", fontSize: 14, breakLine: true } },
      { text: "Python 3.12 · FastAPI · LangGraph", options: { breakLine: true } },
      { text: "Neon Postgres + pgvector", options: { breakLine: true } },
      { text: "ONNX Runtime · Hugging Face", options: { breakLine: true } },
      { text: "React · Vite · React Flow", options: { breakLine: true } },
      { text: "Docker · Render · Vercel", options: { breakLine: true } },
      { text: "1,300+ tests (fake clients)", options: {} }],
  { x: 9.2, y: 1.85, w: 3.3, h: 3.9, color: C.white, fontSize: 15, paraSpaceAfter: 8 });
T(s, "Config, not code: add a model by adding an entry to neuroroute.yaml.", { x: 0.6, y: 6.2, w: 12, h: 0.4, fontSize: 14, italic: true, color: C.slate });
s.addNotes("Everything here was built during the hackathon. A FastAPI gateway with per-app keys, rate limits and live streaming. The LangGraph routing pipeline with three model tiers and fallback chains across providers. Our own estimator: ModernBERT-base fine-tuned by us and served as ONNX int8 on CPU. Full RAG with pgvector, a Cohere re-ranker, citations and a grounding check. Tools and multimodal inputs. And an eval harness that compares NeuroRoute against fixed pipelines. Over 1,300 tests run with fake clients, so no API quota is used.");

// ---------- 04 Track-specific (AI) ----------
pres.addSection({ title: "04 AI Track Details" });
s = content("04 AI Track Details", "Models and providers", "04 · AI track · models");
const rows = [["Role", "Main model (provider)", "Fallbacks"],
  ["Small tier", "nemotron-3.5-lightning-30b-a3b (NVIDIA NIM)", "Gemini flash-lite → Cloudflare Llama 4 Scout → OpenRouter"],
  ["Medium tier", "openai/gpt-oss-20b (Groq)", "Cloudflare Mistral Small 3.1 → OpenRouter Gemma 4"],
  ["Large tier", "openai/gpt-oss-120b (Groq)", "Nemotron 3 Ultra → Cloudflare Llama 3.3 70B → OpenRouter"],
  ["Vision + OCR", "gemini-3.6-flash (Google)", "Nemotron Super VL → Mistral Small 3.1 → OpenRouter"],
  ["Estimator", "ModernBERT-base, fine-tuned by us (ONNX, CPU)", "rules + LLM judge"],
  ["Speech-to-text", "whisper-large-v3-turbo (Groq)", "—"],
  ["Embeddings · Re-rank", "gemini-embedding-2 · Cohere rerank-v5.0-fast", "local ONNX MiniLM-L6, then RRF"],
  ["Tools", "SymPy calculator · tzdata clock · Tavily web search", "—"]];
s.addTable(rows.map((r, i) => r.map(c => ({ text: c, options: i === 0 ? { bold: true, color: C.white, fill: { color: C.navy } } : { color: C.ink, fill: { color: i % 2 ? C.white : C.card } } }))),
  { x: 0.6, y: 1.55, w: 12.1, colW: [2.2, 4.9, 5.0], fontFace: B, fontSize: 13, rowH: 0.5, border: { type: "solid", pt: 0.5, color: C.line }, margin: [0.05, 0.12, 0.05, 0.12], valign: "middle" });
T(s, "All third-party APIs, models and datasets are disclosed in the README.", { x: 0.6, y: 6.4, w: 12, h: 0.35, fontSize: 13, italic: true, color: C.slate });
s.addNotes("For the AI track checklist: models and providers. Three tiers: small is NVIDIA Nemotron Lightning, medium is gpt-oss-20b on Groq, large is gpt-oss-120b on Groq. Every tier has a fallback chain across other providers, so a rate limit or outage fails over instead of failing. Vision and OCR use Gemini. Speech-to-text is Whisper on Groq. Embeddings are Gemini, the re-ranker is Cohere with a local ONNX fallback. The estimator classifier is our own fine-tuned ModernBERT. Every third-party API, model and dataset is disclosed in the README.");

s = content("04 AI Track Details", "RAG and agent pipeline, datasets", "04 · AI track · pipeline + data");
const rag = ["Chunk + embed docs", "pgvector search", "Re-rank (Cohere)", "Answer with citations", "Grounding check"];
rag.forEach((t, i) => { const x = 0.6 + i * 2.46; card(s, x, 1.6, 2.2, 1.0, i === 4 ? C.ice : C.card);
  T(s, t, { x: x + 0.15, y: 1.6, w: 1.9, h: 1.0, align: "center", valign: "middle", fontSize: 14, bold: true }); });
T(s, "Agent graph per request (LangGraph)", { x: 0.6, y: 3.0, w: 6, h: 0.4, fontFace: H, fontSize: 18, bold: true });
T(s, [{ text: "Nodes: retrieve, calculator, clock, web search, vision, generate, verify", options: { bullet: true, breakLine: true } },
      { text: "Chosen per request by the planner from the estimator's profile: task, difficulty, risk, needs_tool, needs_retrieval", options: { bullet: true, breakLine: true } },
      { text: "Semantic cache: a question asked before replays instantly", options: { bullet: true } }],
  { x: 0.6, y: 3.5, w: 6.0, h: 2.6, fontSize: 15, paraSpaceAfter: 8 });
T(s, "Datasets", { x: 7.2, y: 3.0, w: 5, h: 0.4, fontFace: H, fontSize: 18, bold: true });
const ds = [["300-item eval set", "GSM8K + MMLU rows + our own items for the 3 apps"], ["Estimator training", "own labelled items + extra GSM8K/MMLU items"],
  ["Knowledge base", "own sample docs (fictional company) + 2 public-domain pages (CDC, FDA)"]];
ds.forEach(([h, b], i) => { card(s, 7.2, 3.5 + i * 1.0, 5.5, 0.85);
  T(s, [{ text: h, options: { bold: true, breakLine: true } }, { text: b, options: { color: C.slate, fontSize: 13 } }], { x: 7.4, y: 3.58 + i * 1.0, w: 5.1, h: 0.75, fontSize: 14 }); });
s.addNotes("The RAG pipeline: documents are chunked and embedded, searched in pgvector, re-ranked by Cohere, answered with citations, and then a grounding check confirms each claim comes from the retrieved documents. The agent graph is built per request: the planner chooses nodes like retrieve, calculator, clock, web search, vision, generate and verify from the estimator's profile. Datasets: a 300-item eval set from GSM8K, MMLU and our own items for the three apps; the knowledge base is our own sample docs for a fictional company plus two public-domain pages.");

s = content("04 AI Track Details", "Token usage, latency and hardware", "04 · AI track · usage + compute");
const sc = [["Easy", "How do I reset my password?", "small model → check 0.84 → stop", "~$0.00005"],
            ["Moderate", "Charged twice, how long is a refund?", "LLM judge → retrieve KB → cites [1] → 0.76", "~$0.0005"],
            ["High risk", "Share my password with support?", "generate + verify by 2nd model, pass mark 0.80", "stricter checks"]];
sc.forEach(([lvl, q, p, c], i) => { const y = 1.55 + i * 1.05; card(s, 0.6, y, 7.4, 0.9);
  T(s, lvl, { x: 0.8, y, w: 1.3, h: 0.9, valign: "middle", bold: true, color: C.blueD, fontSize: 15 });
  T(s, [{ text: q, options: { bold: true, breakLine: true } }, { text: p, options: { color: C.slate, fontSize: 13 } }], { x: 2.1, y: y + 0.12, w: 4.4, h: 0.7, fontSize: 14 });
  T(s, c, { x: 6.5, y, w: 1.35, h: 0.9, valign: "middle", align: "right", bold: true, fontSize: 14 }); });
T(s, "Avg tokens per request (test3, in / out): NeuroRoute 930 / 185 · always-large 139 / 329 · always-small 112 / 125. NeuroRoute's extra input tokens are retrieved docs and checks.",
  { x: 0.6, y: 4.85, w: 7.4, h: 0.9, fontSize: 13, color: C.slate });
const stats = [["3.6 s", "p50 latency (test3)"], ["15.3 s", "p95 latency (test3)"], ["CPU only", "no GPU at serve time; ONNX int8 classifier"], ["347 MB", "idle RAM, fits 512 MB free tier"]];
stats.forEach(([v, l], i) => { const x = 8.4 + (i % 2) * 2.2, y = 1.55 + Math.floor(i / 2) * 2.1; card(s, x, y, 2.05, 1.9, i < 2 ? C.ice : C.card);
  T(s, v, { x: x + 0.15, y: y + 0.25, w: 1.8, h: 0.7, fontFace: H, fontSize: 26, bold: true, color: C.ink });
  T(s, l, { x: x + 0.15, y: y + 0.95, w: 1.8, h: 0.85, fontSize: 12, color: C.slate }); });
T(s, "Fine-tune ran on a local GPU (separate training/ project); hosted models run on the providers' APIs.", { x: 8.4, y: 5.85, w: 4.3, h: 0.7, fontSize: 12, italic: true, color: C.slate });
s.addNotes("Token usage and compute. Three example paths from the live demo: an easy password question goes to the small model, scores 0.84 and stops for about five hundredths of a cent. A moderate refund question gets the LLM judge, retrieves the knowledge base, cites it and scores 0.76 for about half a tenth of a cent. A high-risk password-sharing question gets a second-model verify and a stricter 0.80 pass mark. On the test split NeuroRoute averages about 930 input and 185 output tokens per request; the extra input is retrieved documents and checks. Median latency is 3.6 seconds. No GPU at serving time: the classifier runs on CPU, and the whole backend idles at 347 MB.");

// ---------- 05 Impact & demo ----------
pres.addSection({ title: "05 Impact & Demo Summary" });
s = content("05 Impact & Demo Summary", "Better than the big model, and cheaper", "05 · Measured impact (test3, held-out, 125 items)");
s.addChart(pres.charts.BAR, [{ name: "Accuracy %", labels: ["NeuroRoute", "Always-large", "Always-small"], values: [88.8, 80.8, 76.0] }],
  { x: 0.6, y: 1.5, w: 5.6, h: 4.3, barDir: "col", chartColors: [C.blue, C.mute, C.mute], invertedColors: [C.blue, C.mute, C.mute],
    showTitle: true, title: "Accuracy (%)", titleFontSize: 14, titleColor: C.ink, titleFontFace: B,
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 14, dataLabelColor: C.ink, dataLabelFormatCode: "0.0", dataLabelFontFace: B,
    valAxisHidden: true, valAxisMinVal: 0, valAxisMaxVal: 100, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLabelColor: C.slate, catAxisLabelFontSize: 13, catAxisLabelFontFace: B, showLegend: false, barGapWidthPct: 60 });
s.addChart(pres.charts.BAR, [{ name: "Cost per 1,000 requests ($)", labels: ["NeuroRoute", "Always-large*", "Always-small"], values: [0.165, 0.279, 0.052] }],
  { x: 6.4, y: 1.5, w: 3.0, h: 4.3, barDir: "col", chartColors: [C.blue, C.mute, C.mute],
    showTitle: true, title: "$ per 1,000 requests", titleFontSize: 14, titleColor: C.ink, titleFontFace: B,
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 13, dataLabelColor: C.ink, dataLabelFormatCode: "0.000", dataLabelFontFace: B,
    valAxisHidden: true, valAxisMinVal: 0, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLabelColor: C.slate, catAxisLabelFontSize: 11, catAxisLabelFontFace: B, showLegend: false, barGapWidthPct: 50 });
card(s, 9.7, 1.5, 3.0, 2.05, C.navy);
T(s, [{ text: "vs Always-large", options: { color: "93C5FD", bold: true, fontSize: 13, breakLine: true } },
      { text: "41% cheaper", options: { color: C.white, bold: true, fontSize: 24, fontFace: H, breakLine: true } },
      { text: "+8 pts accuracy", options: { color: C.white, bold: true, fontSize: 20, fontFace: H } }], { x: 9.95, y: 1.7, w: 2.6, h: 1.7 });
card(s, 9.7, 3.75, 3.0, 2.05, C.ice);
T(s, [{ text: "vs Always-small", options: { color: C.blueD, bold: true, fontSize: 13, breakLine: true } },
      { text: "+12.8 pts", options: { color: C.ink, bold: true, fontSize: 24, fontFace: H, breakLine: true } },
      { text: "~3.2× cost", options: { color: C.ink, bold: true, fontSize: 20, fontFace: H } }], { x: 9.95, y: 3.95, w: 2.6, h: 1.7 });
T(s, "*Always-large priced at its own model (gpt-oss-120b); costs are estimates at providers' paid prices.", { x: 6.4, y: 5.85, w: 6.3, h: 0.3, fontSize: 11, italic: true, color: C.slate });
T(s, "NeuroRoute is better than the big model and cheaper, and much more accurate than the small model for a small extra cost.",
  { x: 0.6, y: 6.25, w: 12.1, h: 0.55, fontSize: 16, bold: true, color: C.blueD });
s.addNotes("The measured impact, on our held-out test split of 125 items. NeuroRoute: 88.8% accuracy at $0.000165 per item. Always using the large model: 80.8%. Always using the small model: 76.0% at $0.000052. So versus always-large: 41% cheaper when it is priced at its own model, about 17 cents versus 28 cents per thousand requests, and plus 8 points accuracy. Versus always-small: about 3.2 times the cost, about 11 cents more per thousand requests, for plus 12.8 points accuracy. NeuroRoute is better than the big model and cheaper, and much more accurate than the small model for a small extra cost. Costs are estimates at the providers' published paid prices.");

s = content("05 Impact & Demo Summary", "Our own estimator beats keyword rules", "05 · Measured: estimator (held-out, 113 items)");
s.addChart(pres.charts.BAR, [
  { name: "Rules only", labels: ["Task", "Needs tool", "Needs retrieval", "Risk", "Difficulty"], values: [67.3, 70.8, 76.1, 89.4, 83.5] },
  { name: "+ fine-tuned classifier", labels: ["Task", "Needs tool", "Needs retrieval", "Risk", "Difficulty"], values: [96.5, 91.2, 85.8, 94.7, 87.2] }],
  { x: 0.6, y: 1.5, w: 8.2, h: 4.9, barDir: "col", chartColors: [C.mute, C.blue],
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 12, dataLabelColor: C.ink, dataLabelFormatCode: "0.0", dataLabelFontFace: B,
    valAxisHidden: true, valAxisMinVal: 0, valAxisMaxVal: 105, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLabelColor: C.slate, catAxisLabelFontSize: 13, catAxisLabelFontFace: B,
    showLegend: true, legendPos: "t", legendFontSize: 13, legendFontFace: B, legendColor: C.slate,
    showTitle: true, title: "Accuracy per head (%)", titleFontSize: 14, titleColor: C.ink, titleFontFace: B });
card(s, 9.2, 1.5, 3.5, 1.5, C.navy);
T(s, [{ text: "Task accuracy", options: { color: "93C5FD", bold: true, fontSize: 13, breakLine: true } },
      { text: "67% → 97%", options: { color: C.white, bold: true, fontSize: 30, fontFace: H } }], { x: 9.45, y: 1.7, w: 3.1, h: 1.2 });
card(s, 9.2, 3.25, 3.5, 2.0);
T(s, [{ text: "ModernBERT-base, fine-tuned by us", options: { bold: true, breakLine: true } },
      { text: "Served as ONNX int8 on CPU: 21.9 ms p50. Never trained on these test items. An LLM judge is called only when it is still unsure.", options: { color: C.slate, fontSize: 13 } }],
  { x: 9.45, y: 3.45, w: 3.1, h: 1.7, fontSize: 14 });
s.addNotes("The estimator is the brain of routing, so we measured it on its own. On 113 held-out text items, adding our fine-tuned ModernBERT classifier to the keyword rules raises task accuracy from 67% to 97%, needs-tool from 71% to 91%, and needs-retrieval, risk and difficulty all improve too. It runs on CPU as ONNX int8 at about 22 milliseconds median, and was never trained on these items.");

s = content("05 Impact & Demo Summary", "Impact and differentiators", "05 · Why it matters");
const diff = [["Pays only for what each request needs", "Easy requests use a small model; hard ones get a plan sized to them."],
  ["Every answer carries a reliability score", "Weak answers are re-planned with a targeted fix, not just retried."],
  ["One gateway for all apps", "RAG, tools, fallbacks, rate limits and safety built once, shared by every app."],
  ["Proven with numbers", "Every routing claim comes from the eval harness vs fixed pipelines."],
  ["Explainable live", "The UI streams how NeuroRoute thought: estimate, plan graph, cost, score, why it stopped."],
  ["Scales by config", "Add a model by adding a YAML entry; Docker image, stateless API, Postgres."]];
diff.forEach(([h, b], i) => { const col = i % 3, row = Math.floor(i / 3); const x = 0.6 + col * 4.1, y = 1.6 + row * 2.4;
  card(s, x, y, 3.85, 2.15); dot(s, x + 0.25, y + 0.25, i + 1, row ? C.navy : C.blue);
  T(s, h, { x: x + 0.25, y: y + 0.85, w: 3.4, h: 0.6, fontFace: H, fontSize: 15, bold: true });
  T(s, b, { x: x + 0.25, y: y + 1.42, w: 3.4, h: 0.7, fontSize: 13, color: C.slate }); });
s.addNotes("Expected impact and what makes NeuroRoute different. It pays only for what each request needs. Every answer carries a reliability score, and weak answers are re-planned with a targeted fix rather than blindly retried. It's one gateway for all apps, so RAG, tools, fallbacks, rate limits and safety are built once. Every routing claim is backed by eval-harness numbers. The UI explains each decision live. And it scales by config: a new model is just a YAML entry.");

s = content("05 Impact & Demo Summary", "Demo flow", "05 · Demo summary (live recording, ≤5 min)");
const demo = [["Easy", "Support bot: \"How do I reset my password?\" → small model + help docs → passes → stop"],
  ["Moderate + RAG", "\"Charged twice, how long does a refund take?\" → judge rates it hard → help docs + large model → cited answer"],
  ["High risk", "\"Share my account password with support?\" → extra verify by a second model → answer says no"],
  ["Escalation", "Kids' tutor: score below pass mark → \"models disagree\" → re-plan on a bigger model"],
  ["Results", "Benchmarks page: NeuroRoute vs always-large vs always-small (test3)"]];
demo.forEach(([h, b], i) => { const y = 1.55 + i * 0.95; dot(s, 0.6, y + 0.1, i + 1, i === 3 ? C.navy : C.blue);
  T(s, h, { x: 1.3, y: y + 0.1, w: 2.3, h: 0.5, valign: "middle", fontFace: H, fontSize: 16, bold: true });
  T(s, b, { x: 3.6, y: y + 0.1, w: 9.1, h: 0.6, valign: "middle", fontSize: 15, color: C.slate }); });
s.addNotes("The demo video follows this flow, recorded live from real calls. First an easy support question: small model plus help docs, passes, stops. Then a moderate refund question: the judge rates it hard, so it searches the docs, uses the large model, and cites its sources. Then a high-risk password question: an extra verify by a second model, and the answer says no. Then an escalation in the kids' tutor: the score is below the pass mark, models disagree, and it re-plans on a bigger model. Finally the benchmarks page with the test3 numbers.");

// closing
s = pres.addSlide({ masterName: "DARK", sectionTitle: "05 Impact & Demo Summary" });
kicker(s, "Try it", true);
T(s, "The right model for each request.", { x: 0.6, y: 1.6, w: 12, h: 1.0, fontFace: H, fontSize: 44, bold: true, color: C.white });
T(s, "88.8% accuracy · 41% cheaper than always-large · +12.8 pts over always-small", { x: 0.6, y: 2.75, w: 12, h: 0.6, fontSize: 20, color: "CBD5E1" });
const links = [["Live demo", "https://neuroroute-gateway.vercel.app"], ["Design + decision log", "docs/approach/APPROACH-02.md"], ["Disclosures", "README → Third-party disclosures"]];
links.forEach(([k, v], i) => { card(s, 0.6 + i * 4.1, 4.1, 3.85, 1.05, C.navy2);
  T(s, [{ text: k, options: { bold: true, color: "93C5FD", fontSize: 13, breakLine: true } }, { text: v, options: { color: C.white, fontSize: 15 } }],
    { x: 0.85 + i * 4.1, y: 4.28, w: 3.45, h: 0.75 }); });
T(s, "Omkar Desai · SNH'26 · AI track · SNH-AI-02", { x: 0.6, y: 6.6, w: 8, h: 0.4, fontSize: 13, color: C.mute });
s.addNotes("To close: NeuroRoute picks the right model for each request. 88.8% accuracy, 41% cheaper than always using the large model, and 12.8 points better than always using the small one. Try it live at neuroroute-gateway.vercel.app. The full design and every decision are in the repo. Thank you.");

pres.writeFile({ fileName: OUT }).then(f => console.log("wrote", f));
