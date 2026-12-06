import { describe, expect, it } from "vitest";
import { clampPanelWidth, keyResize, loadPanelWidth, PANEL_DEFAULT, PANEL_KEY, PANEL_MIN, savePanelWidth } from "./panel";

const mem = (init: Record<string, string> = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
};

describe("panel width", () => {
  it("clamps to the minimum", () => {
    expect(clampPanelWidth(100, 1440)).toBe(PANEL_MIN);
  });
  it("keeps room for the chat column", () => {
    // 1440 - 264 sidebar - 420 chat = 756
    expect(clampPanelWidth(5000, 1440)).toBe(756);
    expect(clampPanelWidth(600, 1440)).toBe(600);
  });
  it("never goes below the minimum on small screens", () => {
    expect(clampPanelWidth(5000, 800)).toBe(PANEL_MIN);
  });
  it("garbage becomes the default", () => {
    expect(clampPanelWidth(Number.NaN, 1440)).toBe(PANEL_DEFAULT);
  });
  it("loads saved width, clamped", () => {
    expect(loadPanelWidth(mem({ [PANEL_KEY]: "500" }), 1440)).toBe(500);
    expect(loadPanelWidth(mem({ [PANEL_KEY]: "9999" }), 1366)).toBe(1366 - 264 - 420);
    expect(loadPanelWidth(mem({ [PANEL_KEY]: "abc" }), 1440)).toBe(PANEL_DEFAULT);
    expect(loadPanelWidth(mem(), 1440)).toBe(PANEL_DEFAULT);
  });
  it("save round-trips", () => {
    const s = mem();
    savePanelWidth(s, 512.4);
    expect(loadPanelWidth(s, 1440)).toBe(512);
  });
  it("arrow keys resize, other keys ignored", () => {
    expect(keyResize(440, "ArrowLeft", 1440)).toBe(464);
    expect(keyResize(440, "ArrowRight", 1440)).toBe(416);
    expect(keyResize(440, "Home", 1440)).toBe(PANEL_MIN);
    expect(keyResize(440, "End", 1440)).toBe(756);
    expect(keyResize(440, "a", 1440)).toBeNull();
  });
});
