import { RiArrowDownLine, RiArrowUpLine, RiInformationLine, RiMenuLine } from "@remixicon/react";
import type { ReactNode } from "react";
import { CartesianGrid, Cell, Legend, Line, LineChart, ResponsiveContainer, Scatter, ScatterChart, Tooltip as RTooltip, XAxis, YAxis, ZAxis } from "recharts";
import { Chip } from "@/components/base/badges/chip";
import { IconButton } from "@/components/base/buttons/icon-button";
import { Table, TableBody, TableCell, TableColumn, TableHeader, TableRow } from "@/components/base/table/table";
import { cx } from "@/utils/cx";
import raw from "./report.json";
import { calibrationPoints, costAccuracyPoints, fairCostLines, fairSaving, label, parseReport, savingsLines, tableRows, type Report } from "./data";

// Chart colours are BoardUI chart tokens (CSS vars work in SVG attributes), so both themes match.
const COLORS: Record<string, string> = { neuroroute: "var(--color-chart-9)", fixed_a: "var(--color-chart-8)", fixed_b: "var(--color-chart-1)" };
const NEUTRAL = "var(--color-chart-neutral)";
const AXIS = { stroke: "var(--color-text-secondary)", fontSize: 11, tickLine: { stroke: "var(--color-text-secondary)" }, axisLine: { stroke: "var(--color-text-secondary)" } };
const PCT_TICKS = [0, 20, 40, 60, 80, 100];
const yLabel = (value: string) => ({ value, angle: -90, position: "insideLeft" as const, offset: 0, dy: 40, fill: "var(--color-text-secondary)", fontSize: 11 });
const GRID = { stroke: "var(--color-separator-border)", strokeDasharray: "3 3" };
const TIP = {
  contentStyle: {
    background: "var(--color-background-primary-default)",
    border: "1px solid var(--color-border-button-default)",
    borderRadius: 12,
    fontSize: 12,
    boxShadow: "0 4px 16px rgb(0 0 0 / 0.08)",
  },
  labelStyle: { color: "var(--color-text-primary)" },
  itemStyle: { color: "var(--color-text-primary)" },
};

function Card({ title, sub, children, className }: { title: string; sub?: string; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-3xl border border-border-button-default bg-background-primary-default p-4 shadow-xs sm:p-5", className)}>
      <h2 className="text-headline-semibold text-text-primary">{title}</h2>
      {sub && <p className="mt-0.5 text-caption-1-regular text-text-secondary">{sub}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

/** Benchmarks page (T-08.06): the bundled eval report, shown as-is. */
export function BenchmarksPage({ onMenu, navCollapsed }: { onMenu: () => void; navCollapsed?: boolean }) {
  const parsed = parseReport(raw);
  return (
    <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-3xl border border-border-button-default bg-background-secondary-default/60 shadow-xs" aria-label="Benchmarks">
      <header className="flex items-center gap-2 border-b border-separator-border bg-background-primary-default px-3 py-3 sm:px-4">
        <IconButton icon={RiMenuLine} size="small" className={cx(!navCollapsed && "md:hidden")} onClick={onMenu} aria-label="Open menu" />
        <div>
          <h1 className="text-title-3-semibold text-text-primary">Benchmarks</h1>
          <p className="text-caption-1-regular text-text-secondary">NeuroRoute vs fixed pipelines on the same eval items</p>
        </div>
      </header>
      <div className="flex-1 overflow-y-auto">
        {!parsed.ok ? (
          <p role="alert" className="p-6 text-body-regular text-text-error-primary">
            Can't show the report: {parsed.error}
          </p>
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
  const nr = pts.find((p) => p.system === "neuroroute");
  return (
    <div className="mx-auto max-w-6xl space-y-4 p-3 sm:p-5">
      {/* Headline tiles */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-3xl border border-border-button-default bg-background-primary-default p-4 shadow-xs">
          <div className="text-caption-1-regular text-text-secondary">Eval run</div>
          <div className="mt-1 truncate text-title-3-semibold text-text-primary">{r.name}</div>
          <div className="mt-1 text-caption-1-regular text-text-secondary">
            {r.split} split · {total} items
          </div>
        </div>
        {nr && (
          <div className="rounded-3xl border border-border-button-default bg-background-primary-default p-4 shadow-xs">
            <div className="text-caption-1-regular text-text-secondary">NeuroRoute accuracy</div>
            <div className="mt-1 text-title-1-semibold tabular-nums text-text-primary">{nr.accuracyPct}%</div>
            <div className="mt-1 text-caption-1-regular text-text-secondary">${nr.costPer1k} per 1k requests (est.)</div>
          </div>
        )}
        {Object.values(r.savings ?? {}).map((s) => {
          const cheaper = s.saving_pct >= 0;
          const pp = Math.round(s.accuracy_delta * 1000) / 10;
          const fair = fairSaving(r, s.vs);
          return (
            <div key={s.vs} className="rounded-3xl border border-border-button-default bg-background-primary-default p-4 shadow-xs">
              <div className="truncate text-caption-1-regular text-text-secondary">Cost vs {label(s.vs)}</div>
              <div className="mt-1 flex items-center gap-2">
                <span className="text-title-1-semibold tabular-nums text-text-primary">{Math.abs(Math.round(s.saving_pct * 10) / 10)}%</span>
                <Chip color={cheaper ? "lime" : "yellow"} variant="caption" className="gap-0.5">
                  {cheaper ? <RiArrowDownLine className="size-3" aria-hidden /> : <RiArrowUpLine className="size-3" aria-hidden />}
                  {cheaper ? "lower" : "higher"}
                </Chip>
              </div>
              <div className="mt-1 text-caption-1-regular text-text-secondary">{pp === 0 ? "same accuracy" : `${pp > 0 ? "+" : ""}${pp} pts accuracy`}</div>
              {fair && (
                <div className="mt-1 text-caption-1-regular text-text-secondary">
                  At its own model's price: <b className="text-text-primary">{Math.abs(fair.pct)}% {fair.pct >= 0 ? "lower" : "higher"}</b>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex items-start gap-2 rounded-2xl bg-background-primary-default px-4 py-3 text-body-2-regular text-text-secondary">
        <RiInformationLine className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div>
          <ul className="space-y-0.5 text-text-primary">
            {savingsLines(r).map((l) => (
              <li key={l}>NeuroRoute {l}</li>
            ))}
            {fairCostLines(r).map((l) => (
              <li key={l}>NeuroRoute {l}</li>
            ))}
          </ul>
          <p className="mt-1">
            Costs are <b>estimates</b> at published paid prices (free-tier calls are not billed). Errors count as wrong. Numbers are shown exactly as the eval harness wrote them.
          </p>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Cost vs accuracy" sub="Up and left is better. Cost per 1,000 requests (estimate).">
          <div className="h-72">
            <ResponsiveContainer>
              <ScatterChart margin={{ top: 16, right: 20, bottom: 24, left: 12 }}>
                <CartesianGrid {...GRID} />
                <XAxis
                  type="number"
                  dataKey="costPer1k"
                  name="$ / 1k req"
                  domain={[0, "auto"]}
                  tickCount={6}
                  tickFormatter={(v: number) => "$" + v}
                  {...AXIS}
                  label={{ value: "$ per 1k requests (est.)", position: "insideBottom", offset: -10, fill: "var(--color-text-secondary)", fontSize: 11 }}
                />
                <YAxis type="number" dataKey="accuracyPct" name="Accuracy" unit="%" domain={[0, 100]} ticks={PCT_TICKS} {...AXIS} label={yLabel("Accuracy")} />
                <RTooltip {...TIP} cursor={{ strokeDasharray: "3 3", stroke: "var(--color-chart-cursor)" }} />
                <ZAxis range={[180, 180]} />
                <Scatter name="Systems" data={pts} isAnimationActive={false}>
                  {pts.map((p) => (
                    <Cell key={p.system} fill={COLORS[p.system] ?? NEUTRAL} stroke="var(--color-background-primary-default)" strokeWidth={2} />
                  ))}
                </Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </div>
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-caption-1-regular text-text-primary">
            {pts.map((p) => (
              <li key={p.system} className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{ background: COLORS[p.system] ?? NEUTRAL }} />
                {p.name}: {p.accuracyPct}% · {"$"}
                {p.costPer1k}/1k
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
              <LineChart data={cal} margin={{ top: 16, right: 20, bottom: 24, left: 12 }}>
                <CartesianGrid {...GRID} />
                <XAxis
                  type="number"
                  dataKey="confidencePct"
                  domain={[0, 100]}
                  ticks={PCT_TICKS}
                  unit="%"
                  {...AXIS}
                  label={{ value: "Reliability score (mean per bucket)", position: "insideBottom", offset: -10, fill: "var(--color-text-secondary)", fontSize: 11 }}
                />
                <YAxis type="number" domain={[0, 100]} unit="%" ticks={PCT_TICKS} {...AXIS} label={yLabel("Actual accuracy")} />
                <RTooltip {...TIP} />
                <Legend wrapperStyle={{ fontSize: 11, color: "var(--color-text-secondary)" }} verticalAlign="top" />
                <Line
                  name="Perfect"
                  data={[
                    { confidencePct: 0, accuracyPct: 0 },
                    { confidencePct: 100, accuracyPct: 100 },
                  ]}
                  dataKey="accuracyPct"
                  stroke="var(--color-text-secondary)"
                  strokeDasharray="4 4"
                  dot={false}
                  isAnimationActive={false}
                />
                <Line name="Actual accuracy" dataKey="accuracyPct" stroke="var(--color-chart-9)" strokeWidth={2.5} dot={{ r: 3.5, fill: "var(--color-chart-9)", strokeWidth: 0 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          {r.calibration && <p className="mt-2 text-caption-1-regular text-text-secondary">{r.calibration.note}</p>}
        </Card>
      </div>

      <Card title="Metrics" sub="Fair cost = a fixed system's tokens priced at its own tier model (some answers came from fallback models). Latency includes provider wait; p50 = median, p95 = slowest 5%.">
        <Table aria-label="Benchmark metrics" size="sm" className="tabular-nums">
          <TableHeader>
            {["System", "Accuracy", "Correct", "Cost/item (est.)", "Fair cost/item", "p50", "p95", "Escalation", "Errors"].map((h, i) => (
              <TableColumn key={h} isRowHeader={i === 0}>
                {h}
              </TableColumn>
            ))}
          </TableHeader>
          <TableBody>
            {rows.map((x) => (
              <TableRow key={x.system} id={x.system}>
                <TableCell className="font-medium">{x.system}</TableCell>
                <TableCell>{x.accuracy}</TableCell>
                <TableCell>{x.correct}</TableCell>
                <TableCell>{x.costPerItem}</TableCell>
                <TableCell>{x.fairCostPerItem}</TableCell>
                <TableCell>{x.p50}</TableCell>
                <TableCell>{x.p95}</TableCell>
                <TableCell>{x.escalation}</TableCell>
                <TableCell>{x.errors}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}
