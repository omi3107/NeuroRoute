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

describe("shownSources: one row per document (live 7 Dec)", () => {
  it("drops repeated sections of the same doc, keeps the first", () => {
    const s = [
      { n: 1, title: "Lesson 2", source: "l2.md" },
      { n: 2, title: "Lesson 1", source: "l1.md" },
      { n: 3, title: "Lesson 1", source: "l1.md" },
    ];
    expect(shownSources(s).map((x) => x.n)).toEqual([1, 2]);
  });
});
