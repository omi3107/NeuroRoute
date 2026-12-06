import { useState } from "react";
import { budgetLabel, parseBudgetForm, type Budget } from "../chat/settings";
import { cn } from "../lib/cn";
import { Button } from "../ui/button";

/** Left-nav Settings: Auto budget or custom max cost / max time (T-08.05). */
export function BudgetSettings({ budget, onChange }: { budget: Budget; onChange: (b: Budget) => void }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState(budget.mode);
  const [cost, setCost] = useState(budget.mode === "custom" ? String(budget.maxCostUsd) : "0.001");
  const [ms, setMs] = useState(budget.mode === "custom" ? String(budget.maxMs) : "5000");
  const [error, setError] = useState<string | null>(null);

  const save = () => {
    if (mode === "auto") {
      onChange({ mode: "auto" });
    } else {
      const r = parseBudgetForm(cost, ms);
      if (!r.ok) return setError(r.error);
      onChange(r.budget);
    }
    setError(null);
    setOpen(false);
  };

  const input = "w-full rounded-md border border-line bg-black/20 px-2 py-1 text-sm tabular-nums outline-none focus:border-accent/60";

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="w-full rounded-lg px-3 py-2 text-left text-sm hover:bg-white/5"
      >
        Settings
        <div className="text-xs text-muted">{budgetLabel(budget)}</div>
      </button>
      {open && (
        <form
          className="mx-1 mt-1 space-y-2 rounded-lg border border-line bg-card p-3 text-sm"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <fieldset className="flex gap-1" aria-label="Budget mode">
            {(["auto", "custom"] as const).map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={mode === m}
                onClick={() => setMode(m)}
                className={cn("flex-1 rounded-md px-2 py-1 text-xs capitalize", mode === m ? "bg-accent/20 text-fg ring-1 ring-accent/40" : "text-muted hover:bg-white/5")}
              >
                {m}
              </button>
            ))}
          </fieldset>
          {mode === "auto" ? (
            <p className="text-xs text-muted">NeuroRoute sets the budget from how hard and how risky each question is.</p>
          ) : (
            <>
              <label className="block text-xs text-muted">
                Max cost per request ($)
                <input className={input} inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} />
              </label>
              <label className="block text-xs text-muted">
                Max time (ms)
                <input className={input} inputMode="numeric" value={ms} onChange={(e) => setMs(e.target.value)} />
              </label>
              <p className="text-[11px] text-muted">Too tight? NeuroRoute stops early with a "budget stop" instead of escalating.</p>
            </>
          )}
          {error && <p role="alert" className="text-xs text-bad">{error}</p>}
          <Button size="sm" type="submit" className="w-full">Save</Button>
        </form>
      )}
    </div>
  );
}
