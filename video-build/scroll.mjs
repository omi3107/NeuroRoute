// node scroll.mjs <name> <url> <seconds> [clickText] — records a slow scroll of a page (1600x900 CSS, cropped later)
import { chromium } from "playwright";
import fs from "node:fs";
const [name, url, secs, click] = process.argv.slice(2);
fs.mkdirSync("clips", { recursive: true });
const browser = await chromium.launch();
const ctx = await browser.newContext({
  viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1.2,
  recordVideo: { dir: "clips/tmp", size: { width: 1920, height: 1080 } }, colorScheme: "dark",
});
const page = await ctx.newPage();
const t0 = Date.now();
await page.goto(url, { waitUntil: "networkidle" }).catch(() => {});
if (click) { await page.getByText(click, { exact: true }).first().click(); await page.waitForTimeout(2500); }
const ready = (Date.now() - t0) / 1000;
await page.waitForTimeout(1500);
const steps = Math.round((Number(secs) * 1000) / 400);
for (let i = 0; i < steps; i++) {
  await page.mouse.move(700, 500);
  await page.mouse.wheel(0, 45);
  await page.waitForTimeout(400);
}
const vid = page.video();
await ctx.close(); await browser.close();
fs.renameSync(await vid.path(), `clips/${name}.webm`);
fs.writeFileSync(`clips/${name}.json`, JSON.stringify({ ev: { ready } }));
console.log(name, ready);
