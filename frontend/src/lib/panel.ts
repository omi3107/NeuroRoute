// Right-panel width (T-08.09): drag the left edge or use arrow keys. Pure, tested.

export const PANEL_MIN = 340;
export const PANEL_DEFAULT = 440;
/** Space the chat column keeps, so a wide panel never squeezes it unreadable. */
export const CHAT_MIN = 420;
const SIDEBAR = 264;
export const PANEL_KEY = "nr.panelWidth";

/** Clamp to [PANEL_MIN, viewport - sidebar - CHAT_MIN]; NaN/garbage -> default. */
export function clampPanelWidth(w: number, viewport: number): number {
  const max = Math.max(PANEL_MIN, viewport - SIDEBAR - CHAT_MIN);
  const v = Number.isFinite(w) ? w : PANEL_DEFAULT;
  return Math.round(Math.min(max, Math.max(PANEL_MIN, v)));
}

type Store = Pick<Storage, "getItem" | "setItem">;

export function loadPanelWidth(store: Store | undefined, viewport: number): number {
  let raw: string | null = null;
  try {
    raw = store?.getItem(PANEL_KEY) ?? null;
  } catch {
    /* storage blocked */
  }
  return clampPanelWidth(raw === null ? PANEL_DEFAULT : Number(raw), viewport);
}

export function savePanelWidth(store: Store | undefined, w: number): void {
  try {
    store?.setItem(PANEL_KEY, String(Math.round(w)));
  } catch {
    /* ignore */
  }
}

/** Keyboard resize on the separator: Left widens (panel grows leftwards), Right narrows. */
export function keyResize(w: number, key: string, viewport: number, step = 24): number | null {
  if (key === "ArrowLeft") return clampPanelWidth(w + step, viewport);
  if (key === "ArrowRight") return clampPanelWidth(w - step, viewport);
  if (key === "Home") return clampPanelWidth(PANEL_MIN, viewport);
  if (key === "End") return clampPanelWidth(Number.MAX_SAFE_INTEGER, viewport);
  return null;
}
