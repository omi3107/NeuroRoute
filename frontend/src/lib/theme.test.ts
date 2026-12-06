import { describe, expect, it } from "vitest";
import { applyTheme, loadTheme, otherTheme, saveTheme, THEME_KEY } from "./theme";

const mem = (init: Record<string, string> = {}) => {
  const m = new Map(Object.entries(init));
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
};

describe("theme", () => {
  it("follows the OS when nothing is saved", () => {
    expect(loadTheme(mem(), true)).toBe("dark");
    expect(loadTheme(mem(), false)).toBe("light");
    expect(loadTheme(undefined, true)).toBe("dark");
  });
  it("saved choice beats the OS", () => {
    expect(loadTheme(mem({ [THEME_KEY]: "light" }), true)).toBe("light");
    expect(loadTheme(mem({ [THEME_KEY]: "dark" }), false)).toBe("dark");
  });
  it("ignores tampered values", () => {
    expect(loadTheme(mem({ [THEME_KEY]: "purple" }), false)).toBe("light");
  });
  it("survives blocked storage", () => {
    const bad = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
    expect(loadTheme(bad, true)).toBe("dark");
    expect(() => saveTheme(bad, "dark")).not.toThrow();
  });
  it("round-trips save -> load", () => {
    const s = mem();
    saveTheme(s, "dark");
    expect(loadTheme(s, false)).toBe("dark");
  });
  it("applies the .dark class and color-scheme", () => {
    const classes = new Set<string>();
    const root = {
      classList: { toggle: (c: string, on: boolean) => (on ? classes.add(c) : classes.delete(c), on) } as unknown as DOMTokenList,
      style: { colorScheme: "" },
    };
    applyTheme(root, "dark");
    expect(classes.has("dark")).toBe(true);
    expect(root.style.colorScheme).toBe("dark");
    applyTheme(root, "light");
    expect(classes.has("dark")).toBe(false);
  });
  it("otherTheme flips", () => {
    expect(otherTheme("dark")).toBe("light");
    expect(otherTheme("light")).toBe("dark");
  });
});
