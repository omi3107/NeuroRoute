// Isometric 3D illustrations as SVG -> PNG (transparent background)
const sharp = require("sharp");
const fs = require("fs");
const path = require("path");
const OUT = path.join(__dirname, "img");
fs.mkdirSync(OUT, { recursive: true });

const C30 = Math.cos(Math.PI / 6), S30 = 0.5;
function scene(W, H, s, ox, oy) {
  const parts = [];
  const P = (x, y, z) => [ox + (x - y) * C30 * s, oy + (x + y) * S30 * s - z * s];
  const poly = (pts, fill, stroke, op) => parts.push(`<polygon points="${pts.map(p => p.map(v => v.toFixed(1)).join(",")).join(" ")}" fill="${fill}" ${stroke ? `stroke="${stroke}" stroke-width="1.2"` : ""} ${op != null ? `fill-opacity="${op}"` : ""} stroke-linejoin="round"/>`);
  const shade = (hex, f) => { const n = parseInt(hex.slice(1), 16); let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
    const m = v => Math.max(0, Math.min(255, Math.round(f > 0 ? v + (255 - v) * f : v * (1 + f))));
    return "#" + [m(r), m(g), m(b)].map(v => v.toString(16).padStart(2, "0")).join(""); };
  const box = (x, y, z, w, d, h, col, o = {}) => {
    const st = o.stroke || shade(col, -0.35);
    poly([P(x, y + d, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x, y + d, z + h)], shade(col, -0.15), st, o.op);
    poly([P(x + w, y, z), P(x + w, y + d, z), P(x + w, y + d, z + h), P(x + w, y, z + h)], shade(col, -0.35), st, o.op);
    poly([P(x, y, z + h), P(x + w, y, z + h), P(x + w, y + d, z + h), P(x, y + d, z + h)], shade(col, 0.25), st, o.op);
  };
  const line = (a, b, col, dash, wdt = 2) => { const [x1, y1] = P(...a), [x2, y2] = P(...b);
    parts.push(`<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${col}" stroke-width="${wdt}" ${dash ? `stroke-dasharray="${dash}"` : ""} stroke-linecap="round"/>`); };
  const text = (x, y, t, o = {}) => parts.push(`<text x="${x}" y="${y}" font-family="Arial" font-size="${o.size || 22}" font-weight="${o.bold ? 700 : 400}" fill="${o.color || "#0F172A"}" text-anchor="${o.anchor || "start"}">${t}</text>`);
  const at = (x, y, z) => P(x, y, z);
  const svg = () => `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}"><defs><filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="14"/></filter></defs>${parts.join("")}</svg>`;
  return { box, line, text, at, svg, parts, poly, P, shade };
}
const save = (name, svgStr) => sharp(Buffer.from(svgStr)).trim({ threshold: 1 }).extend({ top: 8, bottom: 8, left: 8, right: 8, background: { r: 0, g: 0, b: 0, alpha: 0 } }).png().toFile(path.join(OUT, name + ".png")).then(() => console.log(name));

// 1. Hero: apps layer -> NeuroRoute gateway layer -> model tiers layer (dark slide)
(function hero() {
  const g = scene(900, 1200, 62, 450, 640);
  // glow under gateway
  const [gx, gy] = g.at(3, 3, 5.4);
  g.parts.push(`<ellipse cx="${gx}" cy="${gy}" rx="260" ry="120" fill="#3B82F6" opacity="0.35" filter="url(#glow)"/>`);
  // bottom: models slab + tier cubes
  g.box(0, 0, 0, 6, 6, 0.35, "#1E293B", { stroke: "#334155" });
  g.box(0.6, 3.9, 0.35, 1.2, 1.2, 0.9, "#93C5FD");
  g.box(2.3, 2.2, 0.35, 1.5, 1.5, 1.5, "#60A5FA");
  g.box(3.9, 0.4, 0.35, 1.8, 1.8, 2.2, "#2563EB");
  // connectors
  [[1.2, 4.5], [3.05, 2.95], [4.8, 1.3]].forEach(([x, y]) => g.line([x, y, 5.4], [x, y, 2.6], "#93C5FD", "4 6"));
  // gateway slab
  g.box(0, 0, 5.4, 6, 6, 0.45, "#3B82F6", { stroke: "#93C5FD", op: 0.8 });
  [[1.35, 4.35], [3.0, 3.0], [4.35, 1.35]].forEach(([x, y]) => g.line([x, y, 8.0], [x, y, 5.85], "#93C5FD", "4 6"));
  // apps slab + app cubes
  g.box(0.4, 0.4, 8.0, 5.2, 5.2, 0.25, "#334155", { stroke: "#475569" });
  g.box(0.9, 3.9, 8.25, 0.9, 0.9, 0.7, "#E2E8F0");
  g.box(2.55, 2.55, 8.25, 0.9, 0.9, 0.7, "#E2E8F0");
  g.box(3.9, 0.9, 8.25, 0.9, 0.9, 0.7, "#E2E8F0");
  const lab = (z, t, c) => { const [x, y] = g.at(6, 0, z); g.text(x + 30, y + 8, t, { color: c, size: 26, bold: true }); };
  
  save("hero", g.svg());
})();

// 2. Fixed pipeline: every input into one big model (light slide)
(function fixed() {
  const g = scene(900, 640, 62, 330, 250);
  const big = [4.2, 0.6, 0, 3.0, 3.0, 3.0];
  const ins = [[-1.2, 0.2, "#93C5FD"], [-1.2, 1.6, "#60A5FA"], [-1.2, 3.0, "#2563EB"]];
  ins.forEach(([x, y]) => g.line([x + 0.8, y + 0.4, 0.4], [4.2, 2.1, 0.4], "#94A3B8", "6 6", 2.5));
  ins.forEach(([x, y, c]) => g.box(x, y, 0, 0.8, 0.8, 0.8, c));
  g.box(...big, "#64748B");
  
  
  save("fixed", g.svg());
})();

// 3. Tiers: small / medium / large, sized to the request (light slide)
(function tiers() {
  const g = scene(900, 620, 60, 300, 210);
  g.box(-0.3, -0.3, -0.25, 7.8, 2.6, 0.25, "#E2E8F0", { stroke: "#CBD5E1" });
  const t = [[0, 0.9, "#93C5FD", 0.9, "Small"], [2.4, 1.3, "#60A5FA", 1.6, "Medium"], [5.0, 1.8, "#2563EB", 2.6, "Large"]];
  const labs = []; t.forEach(([x, s, c, h, n]) => { const y = (2.0 - s) / 2; g.box(x, y, 0, s, s, h, c);
    const [px, py] = g.at(x + s / 2, y + s / 2, h); labs.push([px, py - 62, n]); });
  labs.forEach(([x, y, n]) => g.text(x, y, n, { anchor: "middle", size: 28, bold: true }));
  save("tiers", g.svg());
})();

// 4. GPU chip (light slide)
(function chip() {
  const g = scene(700, 520, 58, 350, 120);
  g.box(0, 0, 0, 5, 5, 0.3, "#334155", { stroke: "#1E293B" });
  for (let i = 0; i < 8; i++) { g.box(0.35 + i * 0.55, 5.0, 0, 0.25, 0.35, 0.12, "#CBD5E1"); g.box(5.0, 0.35 + i * 0.55, 0, 0.35, 0.25, 0.12, "#CBD5E1"); }
  g.box(1.2, 1.2, 0.3, 2.6, 2.6, 0.35, "#3B82F6", { stroke: "#1D4ED8" });
  g.box(1.8, 1.8, 0.65, 1.4, 1.4, 0.15, "#BFDBFE", { stroke: "#93C5FD" });
  save("chip", g.svg());
})();

// 5. Route network: grid of nodes with one highlighted path (dark slide)
(function network() {
  const g = scene(1000, 700, 48, 500, 140);
  const N = 6, gap = 1.6;
  const path = [[0, 0], [1, 0], [1, 1], [2, 1], [3, 1], [3, 2], [4, 2], [4, 3], [5, 3], [5, 4], [5, 5]];
  const on = new Set(path.map(p => p.join(",")));
  for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
    if (i < N - 1) g.line([i * gap + 0.3, j * gap + 0.3, 0.2], [(i + 1) * gap + 0.3, j * gap + 0.3, 0.2], "#334155", null, 2);
    if (j < N - 1) g.line([i * gap + 0.3, j * gap + 0.3, 0.2], [i * gap + 0.3, (j + 1) * gap + 0.3, 0.2], "#334155", null, 2);
  }
  for (let k = 0; k < path.length - 1; k++) { const [a, b] = path[k], [c, d] = path[k + 1];
    g.line([a * gap + 0.3, b * gap + 0.3, 0.2], [c * gap + 0.3, d * gap + 0.3, 0.2], "#60A5FA", null, 5); }
  const cells = []; for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) cells.push([i, j]);
  cells.sort((p, q) => (p[0] + p[1]) - (q[0] + q[1]));
  cells.forEach(([i, j]) => { const hit = on.has(i + "," + j); const h = hit ? 0.5 + ((i + j) % 3) * 0.25 : 0.25;
    g.box(i * gap, j * gap, 0, 0.6, 0.6, h, hit ? "#3B82F6" : "#1E293B", { stroke: hit ? "#93C5FD" : "#334155" }); });
  save("network", g.svg());
})();
