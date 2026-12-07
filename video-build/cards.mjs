// Renders the static cards to PNG (1920x1080).
import { chromium } from "playwright";
import fs from "node:fs";
fs.mkdirSync("cards", { recursive: true });
const css = `
body{margin:0;width:1920px;height:1080px;background:#111214;color:#f1f2f4;font-family:Inter,"Segoe UI",system-ui,sans-serif;display:flex;align-items:center;justify-content:center}
.w{width:1560px}.k{color:#5b8cff;font-weight:600;letter-spacing:.06em;text-transform:uppercase;font-size:26px}
h1{font-size:92px;margin:.2em 0 .25em;line-height:1.05}h2{font-size:60px;margin:.2em 0 .6em}
p{font-size:38px;color:#b4b8c0;line-height:1.4;margin:0}
.row{display:flex;gap:36px;align-items:center;justify-content:center}
.box{border:2px solid #34373d;border-radius:22px;padding:26px 34px;font-size:34px;background:#1a1b1e;text-align:center}
.box small{display:block;color:#8a8f98;font-size:24px;margin-top:6px}
.big{border-color:#e8a33d;color:#e8a33d}.blue{border-color:#5b8cff}.green{border-color:#2fbf71;color:#2fbf71}.red{border-color:#e5484d;color:#e5484d}
.arr{font-size:46px;color:#6b7079}.col{display:flex;flex-direction:column;gap:22px}
ul{font-size:36px;color:#c9ccd2;line-height:1.7;padding-left:1.1em;margin:30px 0 0}
`;
const cards = {
  title: `<div class=w><div class=k>SNH'26 · AI track · SNH-AI-02</div><h1>NeuroRoute</h1><p style="font-size:46px;color:#d8dbe0">Self-optimizing AI inference system</p><p style="margin-top:56px;font-size:34px">One AI gateway that pays only for what each request needs</p><p style="margin-top:70px;font-size:32px;color:#8a8f98">by Omkar Desai</p></div>`,
  problem: `<div class=w><div class=k>The problem</div><h2>Every app sends every request to one big model</h2>
   <div class=row><div class=col><div class=box>AR assistant</div><div class=box>Kids' tutor</div><div class=box>Support bot</div></div>
   <div class=arr>→</div><div class="box big" style="padding:60px 50px">One big model<small>same price for every request</small></div></div>
   <ul><li>Simple questions cost too much and wait too long</li><li>No signal for when an answer can be trusted</li><li>Each app rebuilds retries, document search and safety checks</li></ul></div>`,
  flow: `<div class=w><div class=k>The idea</div><h2>Estimate → plan → run → check → stop or escalate</h2>
   <div class=row style="flex-wrap:nowrap;gap:18px"><div class=box>Request</div><div class=arr>→</div><div class="box blue">Estimator<small>how hard? how risky?</small></div><div class=arr>→</div><div class="box blue">Planner<small>models + tools</small></div><div class=arr>→</div><div class="box blue">Executor<small>runs the plan</small></div><div class=arr>→</div><div class="box blue">Confidence<small>reliability score</small></div></div>
   <div class=row style="margin-top:46px"><div class="box green">passed → answer</div><div class="box red">too low → new, stronger plan</div></div></div>`,
  stack: `<div class=w><div class=k>How it's built</div><h2>The stack</h2>
   <div class=row style="flex-wrap:wrap;justify-content:flex-start;gap:22px">${["FastAPI gateway","LangGraph plans","5 providers: NVIDIA · Groq · Gemini · Cloudflare · OpenRouter","Fine-tuned ModernBERT estimator (ONNX, CPU)","Postgres + pgvector RAG","Gemini embeddings + re-ranker","Docker on Render","React on Vercel"].map(t=>`<div class=box>${t}</div>`).join("")}</div>
   <p style="margin-top:44px">Estimator task accuracy on held-out data: <b style="color:#2fbf71">67% → 96%</b> (rules alone → fine-tuned model)</p></div>`,
  end: `<div class=w style="text-align:center"><h1 style="font-size:84px">NeuroRoute</h1><p style="font-size:44px;color:#d8dbe0">Live: neuroroute-gateway.vercel.app</p><p style="font-size:44px;color:#d8dbe0;margin-top:14px">Code + results: github.com/omi3107/NeuroRoute</p><p style="margin-top:60px;font-size:28px;color:#8a8f98">All demo footage recorded from the live app</p></div>`,
};
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1920, height: 1080 } });
for (const [k, html] of Object.entries(cards)) {
  await p.setContent(`<style>${css}</style>${html}`);
  await p.screenshot({ path: `cards/${k}.png` });
}
await b.close();
console.log(Object.keys(cards).join(" "));
