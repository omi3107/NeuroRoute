// Thinking-log row text (T-08.09): "Plan: a → b" -> head "Plan", query "a → b". Pure, tested.

/** Split at the first ": " so the part after it can show as a query pill. */
export function splitLabel(label: string): { head: string; query?: string } {
  const i = label.indexOf(": ");
  if (i <= 0 || i > 24) return { head: label }; // long heads are sentences, not "verb: query"
  const query = label.slice(i + 2).trim();
  return query ? { head: label.slice(0, i), query } : { head: label };
}
