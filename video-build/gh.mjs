// Scene 7 GitHub take: file list, then a smooth constant-speed scroll (rAF, no wheel steps) to the
// README pipeline diagram and stage table. Viewport = video size, so no scaling jitter.
import { chromium } from "playwright";
import fs from "node:fs";
const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1, colorScheme: "dark",
  recordVideo: { dir: "clips/tmp", size: { width: 1920, height: 1080 } },
});
const page = await ctx.newPage();
const t0 = Date.now();
await page.goto("https://github.com/omi3107/NeuroRoute", { waitUntil: "networkidle" }).catch(() => {});
await page.evaluate(() => (document.body.style.zoom = "1.35"));
await page.waitForTimeout(1500);
const ready = (Date.now() - t0) / 1000;
await page.waitForTimeout(6000); // file list: backend/, training/, eval/, Dockerfile
// smooth scroll to the README "How it works"/pipeline table (first table in the README)
const glide = (y, ms) =>
  page.evaluate(
    ([to, dur]) =>
      new Promise((res) => {
        const from = scrollY, t = performance.now();
        const step = (now) => {
          const k = Math.min(1, (now - t) / dur);
          const e = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2; // ease in-out
          scrollTo(0, from + (to - from) * e);
          k < 1 ? requestAnimationFrame(step) : res();
        };
        requestAnimationFrame(step);
      }),
    [y, ms],
  );
const target = await page.evaluate(() => {
  const z = 1.35;
  const t = document.querySelector("article table");
  const svg = document.querySelector("article .js-render-enrichment-target, article svg[id^='mermaid'], article section[data-type='mermaid']");
  const el = svg || t;
  return el ? el.getBoundingClientRect().top * z + scrollY - 120 : 2500;
});
await glide(target, 5000);
await page.waitForTimeout(5000);
await glide(target + 700, 9000);
await page.waitForTimeout(6000);
const vid = page.video();
await ctx.close(); await browser.close();
fs.renameSync(await vid.path(), "clips/s7gh.webm");
fs.writeFileSync("clips/s7gh.json", JSON.stringify({ ev: { ready } }));
console.log("ready", ready, "target", target);
