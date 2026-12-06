import { RiSettings3Line } from "@remixicon/react";
import { useState } from "react";
import { Button } from "@/components/base/buttons/button";
import { Input } from "@/components/base/input/input";
import { Popover, PopoverHeader, PopoverTrigger } from "@/components/base/popover/popover";
import { SegmentedControl, SegmentedControlItem } from "@/components/base/segmented-control/segmented-control";
import { cx } from "@/utils/cx";
import { budgetLabel, parseBudgetForm, type Budget } from "../chat/settings";

/** Nav "Settings": Auto budget or custom max cost / max time (T-08.05), in a BoardUI popover. */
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

  return (
    <PopoverTrigger isOpen={open} onOpenChange={setOpen}>
      <button
        type="button"
        aria-expanded={open}
        className={cx(
          "flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-start outline-none transition-colors",
          "focus-visible:ring-2 focus-visible:ring-border-focus-ring",
          open ? "bg-background-primary-default text-text-primary shadow-xs" : "text-text-secondary hover:bg-background-secondary-hover hover:text-text-primary",
        )}
      >
        <RiSettings3Line className="size-5 shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="block text-body-medium">Settings</span>
        </span>
        <span className="truncate text-caption-1-regular text-text-secondary">{budgetLabel(budget)}</span>
      </button>
      <Popover placement="right top" className="w-80">
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <PopoverHeader title="Budget" description="How much NeuroRoute may spend per request." />
          <SegmentedControl
            aria-label="Budget mode"
            selectedKeys={[mode]}
            onSelectionChange={(keys) => {
              const k = [...keys][0];
              if (k === "auto" || k === "custom") setMode(k);
            }}
            className="w-full"
          >
            <SegmentedControlItem id="auto" className="flex-1">Auto</SegmentedControlItem>
            <SegmentedControlItem id="custom" className="flex-1">Custom</SegmentedControlItem>
          </SegmentedControl>
          {mode === "auto" ? (
            <p className="text-body-2-regular text-text-secondary">NeuroRoute sets the budget from how hard and how risky each question is.</p>
          ) : (
            <>
              <Input label="Max cost per request ($)" inputMode="decimal" value={cost} onChange={setCost} size="small" />
              <Input label="Max time (ms)" inputMode="numeric" value={ms} onChange={setMs} size="small" />
              <p className="text-caption-1-regular text-text-secondary">Too tight? NeuroRoute stops early with a "budget stop" instead of escalating.</p>
            </>
          )}
          {error && (
            <p role="alert" className="text-caption-1-medium text-text-error-primary">
              {error}
            </p>
          )}
          <Button type="submit" size="small" className="w-full">
            Save
          </Button>
        </form>
      </Popover>
    </PopoverTrigger>
  );
}
