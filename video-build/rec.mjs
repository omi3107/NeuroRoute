// Records one live demo take: node rec.mjs <name> <app> <budget auto|custom> "<question>"
// Output: clips/<name>.webm + clips/<name>.json (event times in s from clip start, final page text).
import { chromium } from "playwright";
import fs from "node:fs";

const [name, app, budget, question] = process.argv.slice(2);
const URL = "https://neuroroute-gateway.vercel.app/";
fs.mkdirSync("clips", { recursive: true });
const W = 1600, H = 900;

const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: W, height: H },
  deviceScaleFactor: 1.2,
  recordVideo: { dir: "clips/tmp", size: { width: 1920, height: 1080 } },
  colorScheme: "dark",
});
const t0 = Date.now();
const ev = {};
const mark = (k) => (ev[k] = (Date.now() - t0) / 1000);
await ctx.addInitScript((b) => {
  if (!sessionStorage.getItem("init")) {
    localStorage.clear();
    if (b === "custom") localStorage.setItem("nr.budget", JSON.stringify({ mode: "custom", maxCostUsd: 0.005, maxMs: 20000 }));
    sessionStorage.setItem("init", "1");
  }
}, budget);
const page = await ctx.newPage();
await page.goto(URL);
await page.getByText("Backend online").waitFor({ timeout: 90000 }).catch(() => {});
if (app !== "none") await page.getByRole("button", { name: new RegExp(app) }).first().click();
await page.waitForTimeout(800);
mark("ready");
if (question) {
  const box = page.getByRole("textbox", { name: "Question" });
  await box.click();
  await box.pressSequentially(question, { delay: 28 });
  await page.waitForTimeout(400);
  mark("send");
  await box.press("Enter");
  await page.getByText("How NeuroRoute thought").waitFor({ timeout: 90000 });
  mark("done");
  await page.waitForTimeout(1500);
  await page.getByText("How NeuroRoute thought").click();
  mark("expanded");
  await page.waitForTimeout(1500);
  // slow scroll through the thinking log
  for (let i = 0; i < 12; i++) {
    await page.mouse.move(W * 0.4, H * 0.5);
    await page.mouse.wheel(0, 120);
    await page.waitForTimeout(350);
  }
  mark("scrolled");
  await page.waitForTimeout(1500);
  // metrics panel: show "vs always-large model"
  for (let i = 0; i < 6; i++) {
    await page.mouse.move(1140, 760);
    await page.mouse.wheel(0, 120);
    await page.waitForTimeout(300);
  }
  mark("metrics");
  await page.waitForTimeout(3000);
} else {
  await page.waitForTimeout(6000);
}
mark("end");
const text = await page.locator("main").innerText().catch(() => "");
const vid = page.video();
await ctx.close();
await browser.close();
fs.renameSync(await vid.path(), `clips/${name}.webm`);
fs.writeFileSync(`clips/${name}.json`, JSON.stringify({ ev, text }, null, 1));
console.log(name, JSON.stringify(ev));
console.log(text.slice(0, 1500));
