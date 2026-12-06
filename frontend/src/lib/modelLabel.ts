// Live "which model is answering" label for the composer (T-08.09). Pure, tested.
import type { Turn } from "../chat/reducer";

export type ModelLabel = {
  state: "auto" | "running" | "done" | "error";
  text: string; // short, shown in the chip
  title: string; // full text for the tooltip / screen readers
  escalated: boolean;
};

const AUTO: ModelLabel = { state: "auto", text: "Auto", title: "NeuroRoute picks the model after you send", escalated: false };

const who = (provider?: string | null, model?: string | null) =>
  [provider, model].filter(Boolean).join(" · ");

/** Label for the latest request: the model running now, else the last model used. */
export function modelLabel(t: Turn | undefined): ModelLabel {
  if (!t) return AUTO;
  const escalated = t.escalations.length > 0;
  const live = t.status !== "done" && t.status !== "error";

  if (live && t.running.length) {
    const key = t.running[t.running.length - 1];
    const pi = Number(key.slice(0, key.indexOf(":")));
    const id = key.slice(key.indexOf(":") + 1);
    const node = t.plans[pi]?.nodes.find((n) => n.id === id);
    const kind = node?.tool ? `tool ${node.tool}` : node?.tier ? `${node.tier} tier` : id;
    return { state: "running", text: kind, title: `Running ${id} (${kind})`, escalated };
  }

  // Last step that named a model (skips tools and steps without one).
  const used = [...t.steps].reverse().find((s) => s.model_id);
  if (used) {
    const name = who(used.provider, used.model_id);
    if (live) return { state: "running", text: name, title: `Last used: ${name}`, escalated };
    return {
      state: t.status === "error" ? "error" : "done",
      text: name,
      title: `${t.status === "error" ? "Failed on" : "Answered by"} ${name}${escalated ? " (after escalation)" : ""}`,
      escalated,
    };
  }
  if (live) return { state: "running", text: "Routing…", title: "Picking a model", escalated };
  if (t.status === "error") return { state: "error", text: "No model", title: "Failed before a model ran", escalated };
  return AUTO;
}
