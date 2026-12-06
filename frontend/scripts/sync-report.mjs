// Copy the newest committed eval report (eval/results/*-report/report.json, by run name order + mtime)
// into src/benchmarks/report.json so the Benchmarks page bundles it. Usage: npm run sync:report [-- <dir>]
import { copyFileSync, existsSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

const results = resolve(import.meta.dirname, "../../eval/results");
const pick = process.argv[2];
const dirs = readdirSync(results)
  .filter((d) => d.endsWith("-report") && !d.startsWith("dry-run") && existsSync(join(results, d, "report.json")))
  .sort((a, b) => statSync(join(results, b, "report.json")).mtimeMs - statSync(join(results, a, "report.json")).mtimeMs);
const dir = pick ?? dirs[0];
if (!dir) throw new Error(`no *-report/report.json under ${results}`);
copyFileSync(join(results, dir, "report.json"), resolve(import.meta.dirname, "../src/benchmarks/report.json"));
console.log(`copied ${dir}/report.json`);
