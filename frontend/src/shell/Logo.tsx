import { cx } from "@/utils/cx";

/** NeuroRoute mark: one input fanning out to three routes (the router idea). */
export function Logo({ className }: { className?: string }) {
  return (
    <span className={cx("grid size-8 shrink-0 place-items-center rounded-[10px] bg-button-primary text-text-white shadow-xs", className)} aria-hidden>
      <svg viewBox="0 0 20 20" className="size-[18px]" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
        <circle cx="4" cy="10" r="2" fill="currentColor" stroke="none" />
        <path d="M6 10h3M9 10c2 0 2.5-5 6-5M9 10h6M9 10c2 0 2.5 5 6 5" />
      </svg>
    </span>
  );
}
