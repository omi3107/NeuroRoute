// NeuroRoute SNH'26 deck. Structure follows https://snh.hiringspectov.com/submission/format/ exactly:
// 01 Basic Information, 02 Problem & Context, 03 Solution Overview, 04 Track-specific guidance (AI),
// 05 Impact & Demo Summary, then the AI track checklist.
// Usage: node build-deck.js <out.pptx> [imgDir]   (needs pptxgenjs; 3D images from gen-3d.js)
const pptxgen = require("pptxgenjs");
const path = require("path");
const OUT = process.argv[2];
const IMG = process.argv[3] || path.join(__dirname, "img");
const img = n => path.join(IMG, n + ".png");
const AR = { hero: 0.755, network: 1.613, fixed: 1.477, tiers: 1.332, chip: 1.6 };

const C = {
  navy: "0B1220", navy2: "16213A", blue: "3B82F6", blueD: "2563EB", ice: "DBEAFE", sky: "93C5FD",
  ink: "0F172A", slate: "475569", mute: "94A3B8", line: "E2E8F0", card: "F1F5F9", white: "FFFFFF", soft: "CBD5E1",
};
const H = "Arial", B = "Calibri";

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.title = "NeuroRoute - SNH'26 SNH-AI-02";
pres.author = "Omkar Desai";
pres.theme = { headFontFace: H, bodyFontFace: B };

pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.white },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.55, w: 12.1, h: 0.8,
        fontFace: H, fontSize: 34, bold: true, color: C.ink, valign: "top", align: "left", margin: 0 }, text: "" } },
    { text: { text: "NeuroRoute · SNH'26 · AI track · SNH-AI-02", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontFace: B, fontSize: 10, color: C.mute, margin: 0 } } },
  ],
  slideNumber: { x: 12.3, y: 7.0, w: 0.5, h: 0.3, fontFace: B, fontSize: 10, color: C.mute, align: "right" },
});
pres.defineSlideMaster({ title: "DARK", background: { color: C.navy }, objects: [] });

const T = (s, text, o) => s.addText(text, Object.assign({ isTextBox: true, fontFace: B, fontSize: 16, color: C.ink, margin: 0, valign: "top" }, o));
const kicker = (s, t, dark) => T(s, t.toUpperCase(), { x: 0.6, y: 0.2, w: 12.1, h: 0.3, fontSize: 12, bold: true, color: dark ? C.sky : C.blueD, charSpacing: 2 });
// exact field label from the SNH format page
const label = (s, t, x, y, w, dark) => T(s, t, { x, y, w, h: 0.3, fontSize: 12, bold: true, color: dark ? C.sky : C.blueD });
const card = (s, x, y, w, h, fill) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill || C.card }, line: { color: fill || C.card }, rectRadius: 0.12 });
const dot = (s, x, y, n, fill) => { s.addShape(pres.shapes.OVAL, { x, y, w: 0.5, h: 0.5, fill: { color: fill || C.blue }, line: { color: fill || C.blue } });
  T(s, String(n), { x, y, w: 0.5, h: 0.5, align: "center", valign: "middle", bold: true, color: C.white, fontSize: 16, fontFace: H }); };
const pic = (s, n, x, y, h, alt) => s.addImage({ path: img(n), x, y, h, w: h * AR[n], altText: alt });
const content = (sec, title, k) => { const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: sec }); s.addText(title, { placeholder: "title" }); kicker(s, k); return s; };

const S1 = "01 Basic Information", S2 = "02 Problem & Context", S3 = "03 Solution Overview",
  S4 = "04 Track-specific guidance", S5 = "05 Impact & Demo Summary", S6 = "Track checklist: AI";

// ================= 01 Basic Information =================
pres.addSection({ title: S1 });
let s = pres.addSlide({ masterName: "DARK", sectionTitle: S1 });
kicker(s, "01 · Basic Information", true);
T(s, "NeuroRoute", { x: 0.6, y: 1.0, w: 7.8, h: 1.2, fontFace: H, fontSize: 66, bold: true, color: C.white });
T(s, "One shared AI gateway that picks the cheapest model-and-tool path that is good enough, checks its own confidence, and escalates only when it has to.",
  { x: 0.6, y: 2.35, w: 7.6, h: 1.2, fontSize: 20, color: C.soft });
[["Full name", "Omkar Desai"], ["Track Name", "AI"], ["Project ID", "SNH-AI-02"], ["Project Title", "NeuroRoute: Self-Optimizing AI Inference Architecture"]].forEach(([k, v], i) => {
  T(s, k, { x: 0.6, y: 3.9 + i * 0.52, w: 1.9, h: 0.4, fontSize: 14, color: C.sky, bold: true });
  T(s, v, { x: 2.5, y: 3.9 + i * 0.52, w: 5.9, h: 0.4, fontSize: 16, color: C.white });
});
T(s, [{ text: "88.8%", options: { bold: true, color: C.white } }, { text: " accuracy on held-out test  ·  ", options: { color: C.soft } },
      { text: "41%", options: { bold: true, color: "60A5FA" } }, { text: " cheaper than always-large  ·  ", options: { color: C.soft } },
      { text: "neuroroute-gateway.vercel.app", options: { color: C.sky, hyperlink: { url: "https://neuroroute-gateway.vercel.app" } } }],
  { x: 0.6, y: 6.25, w: 8.1, h: 0.4, fontSize: 14 });
pic(s, "hero", 8.75, 0.75, 5.6, "3D illustration: apps layer, NeuroRoute gateway layer, small/medium/large model layer");
T(s, "Apps", { x: 12.15, y: 1.05, w: 0.9, h: 0.3, fontSize: 12, bold: true, color: C.soft });
T(s, "Gateway", { x: 12.15, y: 2.9, w: 0.9, h: 0.3, fontSize: 12, bold: true, color: C.sky });
T(s, "Models", { x: 12.15, y: 5.0, w: 0.9, h: 0.3, fontSize: 12, bold: true, color: C.soft });
s.addNotes("Hi, I'm Omkar Desai. This is NeuroRoute, my solo entry for SNH'26, AI track, problem SNH-AI-02: Self-Optimizing AI Inference Architecture. In one line: one shared AI gateway that picks the cheapest model-and-tool path that is good enough, checks its own confidence, and escalates only when it has to. The picture shows the idea: apps on top, the NeuroRoute gateway in the middle, small, medium and large models below. Headline result on our held-out test split: 88.8% accuracy, and 41% cheaper than always using the large model. It's live at neuroroute-gateway.vercel.app.");

// ================= 02 Problem & Context =================
pres.addSection({ title: S2 });
s = content(S2, "One fixed path for every input wastes effort", "02 · Problem & Context");
label(s, "Problem statement", 0.6, 1.5, 7);
T(s, [{ text: "Most AI systems use one fixed path: Input → Model → Output.", options: { bold: true, breakLine: true } },
      { text: "But inputs need very different effort. A simple query wastes a large model, while a hard one may need several models, tools, retrieval or multimodal reasoning.", options: { color: C.slate } }],
  { x: 0.6, y: 1.85, w: 7.0, h: 1.4, fontSize: 17, paraSpaceAfter: 6 });
T(s, "AI teams like yours need an inference system that designs its own computational pathway for every input, deciding:",
  { x: 0.6, y: 3.3, w: 7.0, h: 0.7, fontSize: 16 });
["Which model should run", "Is retrieval needed", "Is vision/audio needed", "Should a tool be called", "Should another model verify",
 "How much budget to give", "When to stop reasoning"].forEach((t, i) => {
  const x = 0.6 + (i % 2) * 3.55, y = 4.1 + Math.floor(i / 2) * 0.62;
  card(s, x, y, 3.4, 0.5, i === 6 ? C.ice : C.card);
  T(s, t, { x: x + 0.2, y, w: 3.1, h: 0.5, valign: "middle", fontSize: 14, bold: true });
});
pic(s, "fixed", 8.0, 1.75, 3.25, "3D illustration: easy, moderate and high-risk inputs all going into one big model");
card(s, 8.0, 5.25, 4.7, 1.3);
T(s, [{ text: "Today: Input → Model → Output", options: { bold: true, breakLine: true } },
      { text: "Easy, moderate and high-risk requests all pay for the same big model.", options: { color: C.slate, fontSize: 14 } }],
  { x: 8.2, y: 5.4, w: 4.3, h: 1.05, fontSize: 15 });
s.addNotes("The problem, as SNH-AI-02 frames it. Most AI systems use one fixed path: input, model, output. But inputs need very different effort. A simple query wastes a large model, while a hard one may need several models, tools, retrieval or multimodal reasoning. So AI teams like yours need an inference system that designs its own computational pathway for every input. It must decide which model runs, whether retrieval, vision or audio, or an external tool is needed, whether another model should verify, how much budget to give, and when to stop reasoning.");

s = content(S2, "Who feels it, and the challenge we map to", "02 · Problem & Context");
label(s, "Target users / stakeholders", 0.6, 1.5, 6);
T(s, "AI/platform teams running several AI apps (an AR assistant, a kids' tutor, a support bot), and the people using those apps.",
  { x: 0.6, y: 1.85, w: 6.0, h: 0.8, fontSize: 15 });
label(s, "Why this problem matters (business or operational relevance)", 0.6, 2.85, 6.2);
[["Cost and latency waste", "\"What time is it?\" and \"explain this X-ray report\" pay the same big-model price."],
 ["No reliability signal", "A wrong answer looks exactly like a right one, so nobody knows when to trust it."],
 ["Scattered orchestration", "Each app re-builds retries, RAG, tools and safety on its own."]].forEach(([h, b], i) => {
  const y = 3.25 + i * 1.1; card(s, 0.6, y, 6.0, 0.95); dot(s, 0.8, y + 0.22, i + 1);
  T(s, [{ text: h, options: { bold: true, breakLine: true } }, { text: b, options: { color: C.slate, fontSize: 13 } }], { x: 1.5, y: y + 0.12, w: 4.95, h: 0.75, fontSize: 15 });
});
card(s, 7.0, 1.5, 5.7, 5.15, C.navy);
label(s, "Mapped hackathon challenge", 7.3, 1.7, 5.2, true);
T(s, "SNH-AI-02 · NeuroRoute: Self-Optimizing AI Inference Architecture", { x: 7.3, y: 2.05, w: 5.2, h: 0.65, fontFace: H, fontSize: 15, bold: true, color: C.white });
T(s, "Input → Complexity Estimator → Model/Tool Graph Generation → Execution → Confidence Check → Escalation/Termination",
  { x: 7.3, y: 2.75, w: 5.2, h: 0.75, fontSize: 13, color: C.sky });
[["≥3 components/models", "3 LLM tiers + vision, speech, re-ranker, own classifier"], ["Dynamic routing", "a model/tool graph per request"],
 ["Confidence estimation", "reliability score 0–1"], ["Cost/latency tracking", "per step, streamed live"],
 ["Automatic escalation", "targeted re-plan when the score is low"], ["Measurable improvement", "+8 pts, 41% cheaper vs fixed large"]].forEach(([a, b], i) => {
  T(s, [{ text: "✓  ", options: { color: "4ADE80", bold: true } }, { text: a + ": ", options: { bold: true, color: C.white } }, { text: b, options: { color: C.soft } }],
    { x: 7.3, y: 3.6 + i * 0.48, w: 5.25, h: 0.45, fontSize: 13 });
});
s.addNotes("Our target users are the AI platform teams behind apps like an AR assistant, a kids' tutor and a support bot, and the people using those apps. Why it matters: simple questions cost too much and wait too long; a wrong answer looks the same as a right one; and each app rebuilds retries, document search, tools and safety on its own. This maps to SNH-AI-02 and its required architecture. On the right is each expected output and how NeuroRoute shows it: more than three models and components, dynamic routing, confidence estimation, cost and latency tracking, automatic escalation, and a measured improvement over a fixed pipeline.");

// ================= 03 Solution Overview =================
pres.addSection({ title: S3 });
s = content(S3, "One gateway: estimate, plan, run, check, escalate", "03 · Solution Overview · Solution architecture / workflow diagram");
const steps = [["Normalizer", "clean input, limits, PII mask, speech-to-text, OCR"], ["Complexity Estimator", "rules → fine-tuned classifier → LLM judge if unsure"],
  ["Planner", "builds the model/tool graph + budget"], ["Executor", "LangGraph: retrieve, tools, generate, verify"],
  ["Confidence Check", "reliability score 0–1 from many signals"], ["Controller", "stop, re-plan with a fix, or budget stop"]];
steps.forEach(([h, b], i) => { const x = 0.6 + i * 2.06; card(s, x, 1.75, 1.86, 2.3, i >= 4 ? C.ice : C.card);
  T(s, String(i + 1).padStart(2, "0"), { x: x + 0.2, y: 1.95, w: 1.5, h: 0.4, fontFace: H, fontSize: 16, bold: true, color: C.blueD });
  T(s, h, { x: x + 0.2, y: 2.35, w: 1.55, h: 0.75, fontFace: H, fontSize: 15, bold: true });
  T(s, b, { x: x + 0.2, y: 3.1, w: 1.55, h: 0.9, fontSize: 12, color: C.slate });
  if (i < 5) s.addShape(pres.shapes.RIGHT_TRIANGLE, { x: x + 1.89, y: 2.8, w: 0.14, h: 0.2, rotate: 90, fill: { color: C.mute }, line: { color: C.mute } }); });
T(s, "↺  weak answer → re-plan with a targeted fix", { x: 8.9, y: 4.15, w: 3.8, h: 0.35, fontSize: 13, bold: true, color: C.blueD, align: "right" });
T(s, "How a weak answer gets fixed", { x: 0.6, y: 4.65, w: 6, h: 0.4, fontFace: H, fontSize: 18, bold: true });
[["Grounding failed", "redo retrieval"], ["Tool disagreement", "re-run the tool"], ["Models disagree / non-answer", "bigger tier"], ["Verifier unhappy", "add web search"]].forEach(([a, b], i) => {
  const x = 0.6 + (i % 2) * 4.0, y = 5.15 + Math.floor(i / 2) * 0.55;
  T(s, [{ text: a + "  →  ", options: { bold: true } }, { text: b, options: { color: C.slate } }], { x, y, w: 3.9, h: 0.45, fontSize: 14 }); });
card(s, 8.9, 4.75, 3.8, 1.55, C.navy);
T(s, [{ text: "Pass mark", options: { bold: true, color: C.sky, fontSize: 13, breakLine: true } },
      { text: "0.70 low risk · 0.80 high risk", options: { color: C.white, fontSize: 16, bold: true, breakLine: true } },
      { text: "Money budget is a hard limit; time is soft (2× cap). Every stage streams live to the UI.", options: { color: C.soft, fontSize: 12 } }],
  { x: 9.15, y: 4.9, w: 3.35, h: 1.3 });
s.addNotes("The solution architecture. NeuroRoute sits in front of all the apps. Each request goes through six stages. The normalizer cleans every input type. The complexity estimator uses keyword rules, then our own fine-tuned classifier, and a small LLM judge only when still unsure. The planner turns that into a model/tool graph with a budget. The executor runs it with LangGraph. The confidence checker combines signals like second-model agreement, verifier grade, tool agreement and grounding into a reliability score. The controller either stops, re-plans with a targeted fix for the signal that failed, or stops on budget. Pass mark is 0.70 for low risk and 0.80 for high risk.");

s = content(S3, "Built end to end during the hackathon", "03 · Solution Overview");
label(s, "What was built during the hackathon", 0.6, 1.5, 8);
[["Gateway API", "FastAPI, per-app API keys, rate limits, streaming (SSE)"], ["Routing pipeline", "LangGraph executor, 3 model tiers, fallback chains across providers"],
 ["Own estimator model", "ModernBERT-base fine-tuned by us, ONNX int8 on CPU"], ["RAG", "pgvector search, Cohere re-ranker, citations, grounding check"],
 ["Tools + multimodal", "calculator, clock, web search; image, audio, PDF/DOCX + OCR"], ["Eval harness", "300-item eval set, compares vs fixed pipelines"]].forEach(([h, b], i) => {
  const x = 0.6 + (i % 2) * 4.1, y = 1.9 + Math.floor(i / 2) * 1.5;
  card(s, x, y, 3.85, 1.3); T(s, h, { x: x + 0.25, y: y + 0.2, w: 3.4, h: 0.4, fontFace: H, fontSize: 16, bold: true });
  T(s, b, { x: x + 0.25, y: y + 0.62, w: 3.4, h: 0.6, fontSize: 13, color: C.slate }); });
card(s, 8.95, 1.5, 3.75, 4.7, C.navy);
label(s, "Key technologies / frameworks leveraged", 9.2, 1.7, 3.3, true);
T(s, [{ text: "Python 3.12 · FastAPI · LangGraph", options: { breakLine: true } }, { text: "Neon Postgres + pgvector", options: { breakLine: true } },
      { text: "ONNX Runtime · Hugging Face", options: { breakLine: true } }, { text: "React · Vite · React Flow", options: { breakLine: true } },
      { text: "Docker · Render · Vercel", options: { breakLine: true } }, { text: "1,300+ tests (fake clients)", options: {} }],
  { x: 9.2, y: 2.35, w: 3.3, h: 3.7, color: C.white, fontSize: 15, paraSpaceAfter: 8 });
T(s, "Config, not code: add a model by adding an entry to neuroroute.yaml.", { x: 0.6, y: 6.45, w: 12, h: 0.4, fontSize: 14, italic: true, color: C.slate });
s.addNotes("Everything here was built during the hackathon. A FastAPI gateway with per-app keys, rate limits and live streaming. The LangGraph routing pipeline with three model tiers and fallback chains across providers. Our own estimator: ModernBERT-base fine-tuned by us and served as ONNX int8 on CPU. Full RAG with pgvector, a Cohere re-ranker, citations and a grounding check. Tools and multimodal inputs. And an eval harness that compares NeuroRoute against fixed pipelines. Key technologies are on the right. Over 1,300 tests run with fake clients, so no API quota is used.");

// ================= 04 Track-specific guidance (AI) =================
pres.addSection({ title: S4 });
s = content(S4, "AI approach and AI-powered components", "04 · Track-specific guidance · AI");
label(s, "AI approach: GenAI / RAG / Agents / Computer Vision / NLP / Speech / Multimodal etc.", 0.6, 1.5, 6.6);
[["GenAI", "3 LLM tiers generate the answers"], ["RAG", "search the app's docs, re-rank, cited answers"], ["Agents", "LangGraph model/tool graph that re-plans itself"],
 ["NLP", "our fine-tuned ModernBERT estimator"], ["Computer Vision", "image Q&A + scanned-PDF OCR"], ["Speech", "Whisper speech-to-text; live voice typing"],
 ["Multimodal", "text, image, audio and documents in one gateway"]].forEach(([a, b], i) => {
  const y = 1.95 + i * 0.66; card(s, 0.6, y, 6.4, 0.56, i % 2 ? C.white : C.card);
  T(s, a, { x: 0.8, y, w: 1.9, h: 0.56, valign: "middle", bold: true, color: C.blueD, fontSize: 15 });
  T(s, b, { x: 2.7, y, w: 4.2, h: 0.56, valign: "middle", fontSize: 14, color: C.slate });
});
label(s, "AI-powered components", 7.4, 1.5, 5.3);
T(s, [{ text: "Complexity Estimator: rules → classifier → LLM judge", options: { bullet: true, breakLine: true } },
      { text: "Planner: model/tool graph + budget per request", options: { bullet: true, breakLine: true } },
      { text: "Small / medium / large tiers, each with a fallback chain", options: { bullet: true, breakLine: true } },
      { text: "Confidence Checker: 2nd-model agreement, verifier, grounding", options: { bullet: true, breakLine: true } },
      { text: "Controller: targeted re-plan or stop", options: { bullet: true, breakLine: true } },
      { text: "Semantic cache: repeat questions replay instantly", options: { bullet: true } }],
  { x: 7.4, y: 1.95, w: 5.3, h: 2.9, fontSize: 14, paraSpaceAfter: 5 });
pic(s, "tiers", 8.6, 4.75, 1.95, "3D illustration: small, medium and large model tiers");
s.addNotes("Section 4, the AI track block. Our AI approach covers most of the listed types: generative AI through three LLM tiers; RAG over each app's documents with re-ranking and citations; an agent-style LangGraph graph that re-plans itself; NLP through our own fine-tuned ModernBERT estimator; computer vision for image questions and scanned PDFs; Whisper speech-to-text for audio, plus live voice typing in the browser; and all of it multimodal through one gateway. The AI-powered components are the estimator, the planner, the three model tiers with fallbacks, the confidence checker, the controller and a semantic cache.");

// ================= 05 Impact & Demo Summary =================
pres.addSection({ title: S5 });
s = content(S5, "Better than the big model, and cheaper", "05 · Impact & Demo Summary · Expected impact or value (efficiency, productivity, scale, experience)");
T(s, "Measured on the held-out test split (test3, 125 items)", { x: 0.6, y: 1.35, w: 8, h: 0.3, fontSize: 13, color: C.slate, italic: true });
s.addChart(pres.charts.BAR, [{ name: "Accuracy %", labels: ["NeuroRoute", "Always-large", "Always-small"], values: [88.8, 80.8, 76.0] }],
  { x: 0.6, y: 1.65, w: 5.6, h: 4.15, barDir: "col", chartColors: [C.blue, C.mute, C.mute], invertedColors: [C.blue, C.mute, C.mute],
    showTitle: true, title: "Accuracy (%)", titleFontSize: 14, titleColor: C.ink, titleFontFace: B,
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 14, dataLabelColor: C.ink, dataLabelFormatCode: "0.0", dataLabelFontFace: B,
    valAxisHidden: true, valAxisMinVal: 0, valAxisMaxVal: 100, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLabelColor: C.slate, catAxisLabelFontSize: 13, catAxisLabelFontFace: B, showLegend: false, barGapWidthPct: 60 });
s.addChart(pres.charts.BAR, [{ name: "Cost per 1,000 requests ($)", labels: ["NeuroRoute", "Always-large*", "Always-small"], values: [0.165, 0.279, 0.052] }],
  { x: 6.4, y: 1.65, w: 3.0, h: 4.15, barDir: "col", chartColors: [C.blue, C.mute, C.mute],
    showTitle: true, title: "$ per 1,000 requests", titleFontSize: 14, titleColor: C.ink, titleFontFace: B,
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 13, dataLabelColor: C.ink, dataLabelFormatCode: "0.000", dataLabelFontFace: B,
    valAxisHidden: true, valAxisMinVal: 0, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    catAxisLabelColor: C.slate, catAxisLabelFontSize: 11, catAxisLabelFontFace: B, showLegend: false, barGapWidthPct: 50 });
card(s, 9.7, 1.65, 3.0, 1.95, C.navy);
T(s, [{ text: "vs Always-large", options: { color: C.sky, bold: true, fontSize: 13, breakLine: true } },
      { text: "41% cheaper", options: { color: C.white, bold: true, fontSize: 24, fontFace: H, breakLine: true } },
      { text: "+8 pts accuracy", options: { color: C.white, bold: true, fontSize: 20, fontFace: H } }], { x: 9.95, y: 1.85, w: 2.6, h: 1.6 });
card(s, 9.7, 3.8, 3.0, 1.95, C.ice);
T(s, [{ text: "vs Always-small", options: { color: C.blueD, bold: true, fontSize: 13, breakLine: true } },
      { text: "+12.8 pts", options: { color: C.ink, bold: true, fontSize: 24, fontFace: H, breakLine: true } },
      { text: "~3.2× cost", options: { color: C.ink, bold: true, fontSize: 20, fontFace: H } }], { x: 9.95, y: 4.0, w: 2.6, h: 1.6 });
T(s, "*Always-large priced at its own model (gpt-oss-120b); costs are estimates at providers' paid prices.", { x: 6.4, y: 5.9, w: 6.3, h: 0.3, fontSize: 11, italic: true, color: C.slate });
T(s, "NeuroRoute is better than the big model and cheaper, and much more accurate than the small model for a small extra cost.",
  { x: 0.6, y: 6.3, w: 12.1, h: 0.55, fontSize: 16, bold: true, color: C.blueD });
s.addNotes("The expected impact, measured on our held-out test split of 125 items. NeuroRoute: 88.8% accuracy at $0.000165 per item. Always using the large model: 80.8%. Always using the small model: 76.0% at $0.000052. So versus always-large: 41% cheaper when it is priced at its own model, about 17 cents versus 28 cents per thousand requests, and plus 8 points accuracy. Versus always-small: about 3.2 times the cost, about 11 cents more per thousand requests, for plus 12.8 points accuracy. NeuroRoute is better than the big model and cheaper, and much more accurate than the small model for a small extra cost. Costs are estimates at the providers' published paid prices.");

s = content(S5, "What makes NeuroRoute different", "05 · Impact & Demo Summary · Key differentiators / innovation");
[["Pays only for what each request needs", "Easy requests use a small model; hard ones get a plan sized to them."],
 ["Every answer carries a reliability score", "Weak answers are re-planned with a targeted fix, not just retried."],
 ["One gateway for all apps", "RAG, tools, fallbacks, rate limits and safety built once, shared by every app."],
 ["Proven with numbers", "Every routing claim comes from the eval harness vs fixed pipelines."],
 ["Explainable live", "The UI streams how NeuroRoute thought: estimate, plan graph, cost, score, why it stopped."],
 ["Scales by config", "Add a model by adding a YAML entry; Docker image, stateless API, Postgres."]].forEach(([h, b], i) => {
  const col = i % 3, row = Math.floor(i / 3); const x = 0.6 + col * 4.1, y = 1.6 + row * 2.4;
  card(s, x, y, 3.85, 2.15); dot(s, x + 0.25, y + 0.25, i + 1, row ? C.navy : C.blue);
  T(s, h, { x: x + 0.25, y: y + 0.85, w: 3.4, h: 0.6, fontFace: H, fontSize: 15, bold: true });
  T(s, b, { x: x + 0.25, y: y + 1.42, w: 3.4, h: 0.7, fontSize: 13, color: C.slate }); });
s.addNotes("Key differentiators. It pays only for what each request needs. Every answer carries a reliability score, and weak answers are re-planned with a targeted fix rather than blindly retried. It's one gateway for all apps, so RAG, tools, fallbacks, rate limits and safety are built once. Every routing claim is backed by eval-harness numbers. The UI explains each decision live. And it scales by config: a new model is just a YAML entry.");

s = content(S5, "Demo flow: what the jury should notice", "05 · Impact & Demo Summary · Demo flow overview (what the jury should notice)");
T(s, "Step", { x: 1.3, y: 1.45, w: 2, h: 0.3, fontSize: 12, bold: true, color: C.mute });
T(s, "What happens", { x: 3.5, y: 1.45, w: 5, h: 0.3, fontSize: 12, bold: true, color: C.mute });
T(s, "Notice", { x: 9.0, y: 1.45, w: 3.7, h: 0.3, fontSize: 12, bold: true, color: C.blueD });
[["Easy", "Support bot: \"How do I change the email on my account?\" → retrieve help docs → small model → check → stop", "score 0.95 · $0.00005 · 81% cheaper than large"],
 ["Moderate + RAG", "\"Charged twice for XR training, can I get a refund?\" → classifier unsure → LLM judge: hard → docs + gpt-oss-120b", "judge called; cites [1] [2]; score 1.00"],
 ["High risk → escalation", "\"Share my password with support?\" → extra verify node → 0.44 < 0.80, grounding failed → retrieve again, plan #2", "\"Escalated\" reason + plan #2; budget stop is flagged, not hidden"],
 ["How it's built", "GitHub repo and README: 5 providers with fallbacks, own ModernBERT estimator, re-plan loop", "one Docker image; config, not code"],
 ["Results", "Benchmarks page: NeuroRoute vs always-large vs always-small (test3, held out)", "88.8% vs 80.8% vs 76.0%"]].forEach(([h, b, n], i) => {
  const y = 1.85 + i * 0.95; dot(s, 0.6, y + 0.1, i + 1, i === 3 ? C.navy : C.blue);
  T(s, h, { x: 1.3, y: y + 0.05, w: 2.1, h: 0.7, valign: "middle", fontFace: H, fontSize: 15, bold: true });
  T(s, b, { x: 3.5, y: y + 0.05, w: 5.3, h: 0.7, valign: "middle", fontSize: 14, color: C.slate });
  card(s, 9.0, y + 0.05, 3.7, 0.65, C.ice);
  T(s, n, { x: 9.2, y: y + 0.05, w: 3.4, h: 0.65, valign: "middle", fontSize: 13, bold: true, color: C.ink });
});
s.addNotes("The demo video follows this flow, recorded live on 7 December. First an easy support question: notice it retrieves the help docs, uses one small model, scores 0.95 and costs about $0.00005, 81% less than the large model. Then a moderate refund question: notice the classifier is unsure, so the LLM judge rates it hard; it reads the docs, answers on gpt-oss-120b and cites two sources. Then a high-risk password question: notice the extra verify node and the 0.80 pass mark; the answer scores 0.44 because one claim is not in the docs, so NeuroRoute escalates with a targeted fix, retrieving again in plan number two, and when the budget runs out it says so instead of hiding it. Then how it is built, and finally the benchmarks page with the test3 numbers.");

// ================= Track checklist: AI =================
pres.addSection({ title: S6 });
s = content(S6, "Models used and their providers", "Track checklist · AI · Models used · Model/provider");
const rows = [["Role", "Models used", "Model/provider · fallbacks"],
  ["Small tier", "nemotron-3.5-lightning-30b-a3b", "NVIDIA NIM · Gemini flash-lite → Cloudflare Llama 4 Scout → OpenRouter"],
  ["Medium tier", "openai/gpt-oss-20b", "Groq · Cloudflare Mistral Small 3.1 → OpenRouter Gemma 4"],
  ["Large tier", "openai/gpt-oss-120b", "Groq · Nemotron 3 Ultra → Cloudflare Llama 3.3 70B → OpenRouter"],
  ["Vision + OCR", "gemini-3.6-flash", "Google · Nemotron Super VL → Mistral Small 3.1 → OpenRouter"],
  ["Estimator", "ModernBERT-base, fine-tuned by us", "own model, ONNX on CPU · rules + LLM judge"],
  ["Helper (grounding, judge, compare)", "nemotron-3.5-lightning, thinking off", "NVIDIA NIM · Gemini flash-lite → Cloudflare Mistral Small 3.1"],
  ["Speech-to-text", "whisper-large-v3-turbo · Web Speech API", "Groq (audio files) · browser (live voice typing)"],
  ["Embeddings · Re-rank", "gemini-embedding-2 · rerank-v5.0-fast", "Google · Cohere · local ONNX MiniLM-L6, then RRF"],
  ["Tools", "calculator · clock · web search", "SymPy · tzdata · Tavily"],
  ["Eval judge (offline)", "gpt-oss-120b or gemini-3.5-flash-lite", "Groq · Google · always from another family than the answer"]];
s.addTable(rows.map((r, i) => r.map(c => ({ text: c, options: i === 0 ? { bold: true, color: C.white, fill: { color: C.navy } } : { color: C.ink, fill: { color: i % 2 ? C.white : C.card } } }))),
  { x: 0.6, y: 1.55, w: 12.1, colW: [2.6, 3.7, 5.8], fontFace: B, fontSize: 12, rowH: 0.41, border: { type: "solid", pt: 0.5, color: C.line }, margin: [0.05, 0.12, 0.05, 0.12], valign: "middle" });
T(s, "All third-party APIs, models and datasets are disclosed in the README. Demo-video voiceover: ElevenLabs TTS (not part of the gateway).", { x: 0.6, y: 6.5, w: 12.1, h: 0.35, fontSize: 13, italic: true, color: C.slate });
s.addNotes("The AI track checklist starts with models and providers. Three tiers: small is NVIDIA Nemotron Lightning, medium is gpt-oss-20b on Groq, large is gpt-oss-120b on Groq. Every tier has a fallback chain across other providers, so a rate limit or outage fails over instead of failing. Vision and OCR use Gemini. A helper model, Nemotron Lightning with thinking off, runs the cheap checks: grounding, the estimator judge and answer comparison. Speech-to-text is Whisper on Groq for audio files; live voice typing uses the browser. Offline, answers are graded by a judge model from a different family than the one that answered. Embeddings are Gemini, the re-ranker is Cohere with a local ONNX fallback. The estimator classifier is our own fine-tuned ModernBERT. Every third-party API, model and dataset is disclosed in the README, including ElevenLabs, which only voiced the demo video.");

s = content(S6, "Datasets and our fine-tuned estimator", "Track checklist · AI · Dataset(s) · Fine-tuning details · Training time");
label(s, "Dataset(s), if applicable", 0.6, 1.5, 4);
[["300-item eval set", "GSM8K + MMLU rows + our own items for the 3 apps"], ["Estimator training rows", "own items + extra GSM8K/MMLU, labelled by running them on the tiers (medium: Groq qwen3.8-27b, labels only)"],
 ["Knowledge base", "own sample docs (fictional company) + 2 public-domain pages (CDC, FDA)"]].forEach(([h, b], i) => {
  card(s, 0.6, 1.9 + i * 1.3, 3.9, 1.15);
  T(s, [{ text: h, options: { bold: true, breakLine: true } }, { text: b, options: { color: C.slate, fontSize: 13 } }], { x: 0.8, y: 2.02 + i * 1.3, w: 3.5, h: 0.95, fontSize: 14 }); });
label(s, "Fine-tuning details, if applicable", 4.9, 1.5, 4);
T(s, [{ text: "Base: answerdotai/ModernBERT-base", options: { bullet: true, breakLine: true } },
      { text: "5 heads: task, difficulty, risk, needs_tool, needs_retrieval", options: { bullet: true, breakLine: true } },
      { text: "Final model: 459 training rows", options: { bullet: true, breakLine: true } },
      { text: "fp16, batch 8, max length 256, AdamW", options: { bullet: true, breakLine: true } },
      { text: "Early stopping on held-out macro-F1", options: { bullet: true, breakLine: true } },
      { text: "Exported to ONNX int8 (143 MB) for CPU", options: { bullet: true } }],
  { x: 4.9, y: 1.9, w: 4.0, h: 3.9, fontSize: 14, paraSpaceAfter: 6 });
card(s, 9.3, 1.5, 3.4, 2.75, C.navy);
label(s, "Training time", 9.55, 1.7, 3, true);
pic(s, "chip", 9.75, 4.55, 1.55, "3D illustration of a GPU chip");
T(s, [{ text: "~1.7 min", options: { fontSize: 30, bold: true, fontFace: H, color: C.white, breakLine: true } },
      { text: "final fit: 9 epochs, 522 steps (best 6)", options: { color: C.soft, breakLine: true } },
      { text: "~78 min incl. 5-fold cross-validation + config sweep", options: { color: C.soft, breakLine: true } },
      { text: " ", options: { fontSize: 6, breakLine: true } },
      { text: "RTX 3060 Laptop (6 GB)", options: { bold: true, color: C.white, breakLine: true } },
      { text: "From file timestamps (6 Dec run)", options: { color: C.mute, fontSize: 11 } }],
  { x: 9.55, y: 2.05, w: 2.95, h: 2.15, fontSize: 13 });
T(s, "The estimator's measured gain over keyword rules is on the next slide.", { x: 0.6, y: 6.25, w: 12, h: 0.35, fontSize: 13, italic: true, color: C.slate });
s.addNotes("Datasets: a 300-item eval set from GSM8K, MMLU and our own items for the three apps; training rows for the estimator, labelled by running them on the model tiers; and a knowledge base of our own sample docs plus two public-domain pages. Fine-tuning: ModernBERT-base with five heads for task, difficulty, risk, needs-tool and needs-retrieval. The final model trained on 459 rows, fp16, batch 8, with early stopping, then exported to ONNX int8 for CPU. Training time: the final fit took about 1.7 minutes, 9 epochs and 522 steps, best epoch 6, on a laptop RTX 3060. The whole run, including five-fold cross-validation and the config sweep, took about 78 minutes. These times come from the file timestamps of that run.");

s = content(S6, "Our fine-tuned estimator beats keyword rules", "Track checklist · AI · Fine-tuning details (result, held-out 113 items)");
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
T(s, [{ text: "Task accuracy", options: { color: C.sky, bold: true, fontSize: 13, breakLine: true } },
      { text: "67.3% → 96.5%", options: { color: C.white, bold: true, fontSize: 30, fontFace: H } }], { x: 9.45, y: 1.7, w: 3.1, h: 1.2 });
card(s, 9.2, 3.25, 3.5, 2.0);
T(s, [{ text: "ModernBERT-base, fine-tuned by us", options: { bold: true, breakLine: true } },
      { text: "Served as ONNX int8 on CPU: 21.9 ms p50. Never trained on these test items. An LLM judge is called only when it is still unsure.", options: { color: C.slate, fontSize: 13 } }],
  { x: 9.45, y: 3.45, w: 3.1, h: 1.7, fontSize: 14 });
s.addNotes("The result of the fine-tune. On 113 held-out text items, adding our fine-tuned ModernBERT classifier to the keyword rules raises task accuracy from 67.3% to 96.5%, needs-tool from 71% to 91%, and needs-retrieval, risk and difficulty all improve too. It runs on CPU as ONNX int8 at about 22 milliseconds median, and was never trained on these items.");

s = content(S6, "Token usage, latency and hardware", "Track checklist · AI · Token usage · End-to-end latency · GPU used + VRAM/memory");
label(s, "Token usage for 2–3 representative scenarios", 0.6, 1.5, 7.4);
T(s, "Measured on test3 (held out, 125 items), NeuroRoute, average per request", { x: 0.6, y: 1.82, w: 7.4, h: 0.3, fontSize: 12, italic: true, color: C.slate });
[["Easy", "small model only, no re-plan", "95 items · $0.000076 · p50 2.7 s", "745 / 95"],
 ["High risk", "stricter checks, 2nd-model verify", "15 items · $0.00024 · p50 3.9 s", "1,248 / 236"],
 ["Escalated", "re-planned at least once", "24 items · $0.000361 · p50 8.0 s", "1,709 / 459"]].forEach(([lvl, q, p, t], i) => {
  const y = 2.2 + i * 0.95; card(s, 0.6, y, 7.4, 0.85);
  T(s, lvl, { x: 0.8, y, w: 1.3, h: 0.85, valign: "middle", bold: true, color: C.blueD, fontSize: 15 });
  T(s, [{ text: q, options: { bold: true, breakLine: true } }, { text: p, options: { color: C.slate, fontSize: 13 } }], { x: 2.1, y: y + 0.1, w: 3.7, h: 0.7, fontSize: 14 });
  T(s, [{ text: t, options: { bold: true, fontSize: 18, fontFace: H, breakLine: true } }, { text: "tokens in / out", options: { fontSize: 11, color: C.slate } }],
    { x: 5.8, y: y + 0.08, w: 2.05, h: 0.72, align: "right" }); });
T(s, "All 125 requests (in / out): NeuroRoute 930 / 185 · always-large 139 / 329 · always-small 112 / 125. NeuroRoute's extra input tokens are retrieved docs and checks.",
  { x: 0.6, y: 5.15, w: 7.4, h: 0.8, fontSize: 13, color: C.slate });
label(s, "End-to-end latency", 8.4, 1.5, 4.3);
[["3.6 s", "p50 (test3)"], ["15.3 s", "p95 (test3)"]].forEach(([v, l], i) => { const x = 8.4 + i * 2.2; card(s, x, 1.9, 2.05, 1.35, C.ice);
  T(s, v, { x: x + 0.15, y: 2.0, w: 1.8, h: 0.6, fontFace: H, fontSize: 26, bold: true });
  T(s, l, { x: x + 0.15, y: 2.65, w: 1.8, h: 0.4, fontSize: 12, color: C.slate }); });
label(s, "GPU used + VRAM/memory", 8.4, 3.5, 4.3);
pic(s, "chip", 8.4, 3.9, 1.0, "3D illustration of a GPU chip");
T(s, [{ text: "Training: RTX 3060 Laptop, 6 GB VRAM, peak 3.8 GB", options: { breakLine: true } },
      { text: "Serving: no GPU; ONNX int8 on CPU", options: {} }], { x: 10.15, y: 3.9, w: 2.6, h: 1.1, fontSize: 12, color: C.ink });
T(s, "Idle RAM 347 MB with the classifier, fits the 512 MB free tier. Hosted models run on the providers' APIs.", { x: 8.4, y: 5.1, w: 4.3, h: 0.8, fontSize: 12, color: C.slate });
s.addNotes("Token usage for three representative scenarios, measured on the held-out test split. Easy requests that stay on the small model with no re-plan, 95 of 125, average about 745 input and 95 output tokens. High-risk requests, which get a second-model verify, average about 1,250 in and 236 out. Requests that were re-planned average about 1,700 in and 460 out. On the test split NeuroRoute averages about 930 input and 185 output tokens per request; the extra input is retrieved documents and checks. End-to-end latency: 3.6 seconds median, 15.3 at p95. GPU: the estimator was trained on a laptop RTX 3060 with 6 GB, peaking at 3.8 GB. At serving time there's no GPU: the classifier runs on CPU and the backend idles at 347 MB.");

s = content(S6, "Embeddings, vector DB and the RAG/agent pipeline", "Track checklist · AI · Embedding / Vector DB details · RAG / Agent / Multimodal pipeline details");
label(s, "RAG / Agent / Multimodal pipeline details", 0.6, 1.5, 7);
["Chunk + embed docs", "Hybrid search", "Re-rank (Cohere)", "Answer with citations", "Grounding check"].forEach((t, i) => {
  const x = 0.6 + i * 2.46; card(s, x, 1.9, 2.2, 0.9, i === 4 ? C.ice : C.card);
  T(s, t, { x: x + 0.15, y: 1.9, w: 1.9, h: 0.9, align: "center", valign: "middle", fontSize: 14, bold: true }); });
T(s, [{ text: "Agent: ", options: { bold: true } }, { text: "LangGraph graph per request; nodes retrieve, calculator, clock, web search, vision, generate, verify", options: { breakLine: true } },
      { text: "Planner input: ", options: { bold: true } }, { text: "estimator profile (task, difficulty, risk, needs_tool, needs_retrieval)", options: { breakLine: true } },
      { text: "Multimodal: ", options: { bold: true } }, { text: "image → vision model; audio → speech-to-text; PDF/DOCX → text, scans → OCR", options: { breakLine: true } },
      { text: "Semantic cache: ", options: { bold: true } }, { text: "a question asked before replays instantly", options: {} }],
  { x: 0.6, y: 3.1, w: 6.2, h: 3.3, fontSize: 14, paraSpaceAfter: 10 });
label(s, "Embedding / Vector DB details, if applicable", 7.2, 3.1, 5.5);
[["Embeddings", "Gemini gemini-embedding-2, 768 dimensions"], ["Vector DB", "Neon Postgres + pgvector; vector top-30 + full-text top-30, merged with RRF"],
 ["Chunks", "search small child chunks; the model reads the parent section"], ["Re-rank", "Cohere rerank-v5.0-fast; local ONNX MiniLM-L6 fallback"]].forEach(([h, b], i) => {
  card(s, 7.2, 3.5 + i * 0.78, 5.5, 0.68);
  T(s, [{ text: h + ": ", options: { bold: true } }, { text: b, options: { color: C.slate } }], { x: 7.4, y: 3.5 + i * 0.78, w: 5.2, h: 0.68, valign: "middle", fontSize: 13 }); });
s.addNotes("The RAG pipeline: documents are chunked and embedded, found with hybrid vector plus keyword search, re-ranked by Cohere, answered with citations, and then a grounding check confirms each claim comes from the retrieved documents. The agent is a LangGraph graph built per request from the estimator's profile. Multimodal inputs: images go to the vision model, audio to speech-to-text, and documents to text extraction or OCR. Embeddings are Gemini, 768 dimensions, stored in Neon Postgres with pgvector; vector and full-text results are merged with reciprocal rank fusion. We search small child chunks but give the model the parent section.");

// closing
s = pres.addSlide({ masterName: "DARK", sectionTitle: S6 });
kicker(s, "Try it", true);
T(s, "The right model for each request.", { x: 0.6, y: 1.4, w: 7.6, h: 1.6, fontFace: H, fontSize: 44, bold: true, color: C.white });
T(s, "88.8% accuracy · 41% cheaper than always-large · +12.8 pts over always-small", { x: 0.6, y: 3.1, w: 7.4, h: 0.9, fontSize: 20, color: C.soft });
[["Live demo", "https://neuroroute-gateway.vercel.app"], ["Code + results", "https://github.com/omi3107/NeuroRoute"], ["Design + decision log", "docs/approach/APPROACH-02.md"], ["Disclosures", "README → Third-party disclosures"]].forEach(([k, v], i) => {
  card(s, 0.6, 4.05 + i * 0.66, 7.0, 0.56, C.navy2);
  T(s, [{ text: k + "   ", options: { bold: true, color: C.sky, fontSize: 13 } }, { text: v, options: { color: C.white, fontSize: 15 } }],
    { x: 0.85, y: 4.05 + i * 0.66, w: 6.6, h: 0.56, valign: "middle" }); });
pic(s, "network", 8.0, 2.0, 3.0, "3D illustration: a highlighted route through a grid of nodes");
T(s, "Omkar Desai · SNH'26 · AI track · SNH-AI-02", { x: 0.6, y: 6.75, w: 8, h: 0.4, fontSize: 13, color: C.mute });
s.addNotes("To close: NeuroRoute picks the right model for each request. 88.8% accuracy, 41% cheaper than always using the large model, and 12.8 points better than always using the small one. Try it live at neuroroute-gateway.vercel.app; the code and every result are on GitHub. The full design and every decision are in the repo. Thank you.");

pres.writeFile({ fileName: OUT }).then(f => console.log("wrote", f));
