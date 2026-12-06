import { CartesianGrid, Cell, ZAxis,Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import raw from "./report.json";
import { calibrationPoints, costAccuracyPoints, parseReport, savingsLines, tableRows, type Report } from "./data";

const COLORS: Record<string, string> = { neuroroute: "#6d5efc", fixed_a: "#f59e0b", fixed_b: "#22c55e" };
const AXIS = { stroke: "#8b8fa3", fontSize: 11 };
const TIP = { contentStyle: { background: "#15161d", border: "1px solid #2a2c38", fontSize: 12 }, labelStyle: { color: "#e5e7eb" } };

function Card({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-card p-4">
      <h2 className="text-sm font-medium">{title}</h2>
      {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

/** Benchmarks page (T-08.06): the bundled eval report, shown as-is. */
export function BenchmarksPage({ onMenu, navCollapsed }: { onMenu: () => void; navCollapsed?: boolean }) {
  const parsed = parseReport(raw);
  return (
    <section className="flex min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-2 border-b border-line px-4 py-3">
        <button type="button" onClick={onMenu} className={navCollapsed ? "text-muted" : "text-muted md:hidden"} aria-label="Open menu">☰</button>
        <h1 className="font-medium">Benchmarks</h1>
      </header>
      <div className="flex-1 overflow-y-auto">
        {!parsed.ok ? (
          <p role="alert" className="p-6 text-sm text-bad">Can't show the report: {parsed.error}</p>
        ) : (
          <Body r={parsed.report} />
        )}
      </div>
    </section>
  );
}

function Body({ r }: { r: Report }) {
  const pts = costAccuracyPoints(r);
  const cal = calibrationPoints(r);
  const rows = tableRows(r);
  const total = r.table[0]?.items ?? 0;
  return (
    <div className="mx-auto max-w-5xl space-y-4 p-4">
      <div className="rounded-xl border border-line bg-panel p-4 text-sm">
        <div>
          Run <b>{r.name}</b> · <b>{r.split}</b> split · {total} items · same items for every system
        </div>
        <ul className="mt-2 space-y-0.5 text-muted">
          {savingsLines(r).map((l) => (
            <li key={l}>NeuroRoute {l}</li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-muted">
          Costs are <b>estimates</b> at published paid prices (free-tier calls are not billed). Errors count as wrong. Numbers are shown exactly as the eval harness wrote them.
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Cost vs accuracy" sub="Up and left is better. Cost per 1,000 requests (estimate).">
          <div className="h-72">
            <ResponsiveContainer>
              <ScatterChart margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2a2c38" />
                <XAxis type="number" dataKey="costPer1k" name="$ / 1k req" domain={[0, "auto"]} tickFormatter={(v: number) => "$" + v} {...AXIS} label={{ value: "$ per 1k requests (est.)", position: "insideBottom", offset: -10, fill: "#8b8fa3", fontSize: 11 }} />
                <YAxis type="number" dataKey="accuracyPct" name="Accuracy" unit="%" domain={[0, 100]} {...AXIS} />
                <Tooltip {...TIP} cursor={{ strokeDasharray: "3 3" }} />
                <ZAxis range={[160, 160]} />
                <Scatter name="Systems" data={pts} isAnimationActive={false}>
                  {pts.map((p) => (
                    <Cell key={p.system} fill={COLORS[p.system] ?? "#8b8fa3"} />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
            {pts.map((p) => (
              <li key={p.system} className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: COLORS[p.system] ?? "#8b8fa3" }} />
                {p.name}: {p.accuracyPct}% · {"$"}{p.costPer1k}/1k
              </li>
            ))}
          </ul>
        </Card>

        <Card
          title="Calibration (NeuroRoute)"
          sub={r.calibration ? `${r.calibration.n} items · ECE ${r.calibration.ece ?? "—"} · ${r.calibration.status}` : "No calibration data in this report."}
        >
          <div className="h-72">
            <ResponsiveContainer>
              <LineChart data={cal} margin={{ top: 10, right: 20, bottom: 20, left: 0 }}>
                <CartesianGrid stroke="#2a2c38" />
                <XAxis type="number" dataKey="confidencePct" domain={[0, 100]} unit="%" {...AXIS} label={{ value: "Reliability score (mean per bucket)", position: "insideBottom", offset: -10, fill: "#8b8fa3", fontSize: 11 }} />
                <YAxis type="number" domain={[0, 100]} unit="%" {...AXIS} />
                <Tooltip {...TIP} />
                <Legend wrapperStyle={{ fontSize: 11 }} verticalAlign="top" />
                <Line name="Perfect" data={[{ confidencePct: 0, accuracyPct: 0 }, { confidencePct: 100, accuracyPct: 100 }]} dataKey="accuracyPct" stroke="#8b8fa3" strokeDasharray="4 4" dot={false} isAnimationActive={false} />
                <Line name="Actual accuracy" dataKey="accuracyPct" stroke="#6d5efc" strokeWidth={2} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          {r.calibration && <p className="mt-2 text-xs text-muted">{r.calibration.note}</p>}
        </Card>
      </div>

      <Card title="Metrics" sub="Latency includes provider wait; p50 = median, p95 = slowest 5%.">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm tabular-nums">
            <thead className="text-xs text-muted">
              <tr>
                {["System", "Accuracy", "Correct", "Cost/item (est.)", "p50", "p95", "Escalation", "Errors"].map((h) => (
                  <th key={h} className="px-2 py-1 font-normal">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((x) => (
                <tr key={x.system} className="border-t border-line">
                  <td className="px-2 py-1.5 font-medium">{x.system}</td>
                  <td className="px-2">{x.accuracy}</td>
                  <td className="px-2">{x.correct}</td>
                  <td className="px-2">{x.costPerItem}</td>
                  <td className="px-2">{x.p50}</td>
                  <td className="px-2">{x.p95}</td>
                  <td className="px-2">{x.escalation}</td>
                  <td className="px-2">{x.errors}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
}
