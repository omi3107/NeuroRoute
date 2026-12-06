import { describe, expect, it } from "vitest";
import { markLetter, shownSources, sourceHost } from "./sources";

describe("sourceHost", () => {
  it("uses the web host without www", () => {
    expect(sourceHost({ title: "T", url: "https://www.reddit.com/r/x" })).toBe("reddit.com");
  });
  it("ignores unsafe urls", () => {
    expect(sourceHost({ title: "T", url: "javascript:alert(1)", source: "kb/billing.md" })).toBe("billing.md");
  });
  it("doc path -> file name", () => {
    expect(sourceHost({ title: "T", source: "support_bot\\billing.md" })).toBe("billing.md");
  });
  it("falls back to title", () => {
    expect(sourceHost({ title: "Billing & refunds" })).toBe("Billing & refunds");
  });
});

describe("markLetter", () => {
  it("first letter or digit, uppercased", () => {
    expect(markLetter("reddit.com")).toBe("R");
    expect(markLetter("_9lives")).toBe("9");
    expect(markLetter("§§")).toBe("•");
  });
});

describe("shownSources", () => {
  it("prefers cited, else all", () => {
    expect(shownSources([{ cited: true }, { cited: false }])).toHaveLength(1);
    expect(shownSources([{ cited: false }, {}])).toHaveLength(2);
  });
});
