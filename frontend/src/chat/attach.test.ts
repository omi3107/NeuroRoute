import { describe, expect, it } from "vitest";
import { attachBody, classify, displayQuestion, type Attachment } from "./attach";
import { safeUrl, splitCitations } from "./citations";
import { MOCK_SOURCES, scenario } from "./mock";
import { initialState, reducer, type Action } from "./reducer";
import type { Source } from "./types";
import { requestBody } from "./useChat";

const MB = 1024 * 1024;
const f = (name: string, type = "", size = 1000) => ({ name, type, size });

describe("classify uploads", () => {
  it.each([
    [f("a.jpg", "image/jpeg"), "image"],
    [f("A.PNG"), "image"],
    [f("v.m4a", "audio/mp4"), "audio"],
    [f("rec.webm"), "audio"],
    [f("doc.pdf", "application/pdf"), "document"],
    [f("notes.MD"), "document"],
  ])("%j -> %s", (file, kind) => expect(classify(file)).toEqual({ ok: true, kind }));

  it("rejects unsupported, empty and oversize files with a reason", () => {
    expect(classify(f("x.gif", "image/gif"))).toMatchObject({ ok: false, error: expect.stringMatching(/Supported/) });
    expect(classify(f("main.py"))).toMatchObject({ ok: false });
    expect(classify(f("a.png", "image/png", 0))).toMatchObject({ ok: false, error: expect.stringMatching(/empty/) });
    expect(classify(f("a.png", "image/png", 5 * MB + 1))).toMatchObject({ ok: false, error: expect.stringMatching(/5 MB image/) });
    expect(classify(f("a.pdf", "", 10 * MB))).toEqual({ ok: true, kind: "document" });
  });
});

describe("request body with attachment", () => {
  const img: Attachment = { kind: "image", name: "p.jpg", size: 3, dataUrl: "data:image/jpeg;base64,AAAA" };
  const doc: Attachment = { kind: "document", name: "r.pdf", size: 3, dataUrl: "data:application/pdf;base64,BBBB" };
  it("image/audio send the data URL; documents send bare base64 + filename", () => {
    expect(attachBody(img)).toEqual({ image: "data:image/jpeg;base64,AAAA" });
    expect(attachBody({ ...img, kind: "audio" })).toEqual({ audio: "data:image/jpeg;base64,AAAA" });
    expect(attachBody(doc)).toEqual({ document: { data: "BBBB", filename: "r.pdf" } });
    expect(attachBody(undefined)).toEqual({});
  });
  it("photo with no text: text field left out, question shows the file", () => {
    expect(requestBody("ar_assistant", "  ", undefined, img)).toEqual({ app_id: "ar_assistant", image: img.dataUrl });
    expect(displayQuestion("", img)).toBe("📎 p.jpg");
    expect(displayQuestion(" what is this? ", img)).toBe("what is this?\n📎 p.jpg");
    expect(displayQuestion("  ", undefined)).toBe("");
  });
});

const S: Source[] = [
  { n: 1, kind: "doc", title: "A" },
  { n: 2, kind: "web", title: "B", url: "https://x.y" },
];

describe("citations", () => {
  it("splits [n], [n][m] and [n, m]; keeps unknown numbers as text", () => {
    const parts = splitCitations("Go [1]. Also [1][2] and [1, 2]. Year [2024] and [3].", S);
    expect(parts.map((p) => ("n" in p ? p.n : p.text))).toEqual(["Go ", 1, ". Also ", 1, 2, " and ", 1, 2, ". Year [2024] and [3]."]);
  });
  it("no sources = whole answer is text; empty answer = no parts", () => {
    expect(splitCitations("x [1]", [])).toEqual([{ text: "x [1]" }]);
    expect(splitCitations("", S)).toEqual([]);
  });
  it("only http(s) urls are links", () => {
    expect(safeUrl("https://a.b/c")).toBe("https://a.b/c");
    expect(safeUrl("javascript:alert(1)")).toBeUndefined();
    expect(safeUrl("not a url")).toBeUndefined();
    expect(safeUrl(undefined)).toBeUndefined();
  });
});

describe("reducer: citation cases", () => {
  const run = (q: string) => {
    const s = scenario(q) as [string, unknown][];
    const acts: Action[] = [{ type: "submit", id: "t", appId: "support_bot", question: q }, ...s.map(([event, data]) => ({ type: "event" as const, id: "t", event, data }))];
    return acts.reduce(reducer, initialState).turns.t;
  };
  it("final sources reach the turn and every [n] in the answer resolves to its section", () => {
    const t = run("refund policy?");
    expect(t.sources).toEqual(MOCK_SOURCES);
    const cited = splitCitations(t.answer ?? "", t.sources).filter((p) => "n" in p);
    expect(cited.length).toBe(3);
    expect(cited[0]).toMatchObject({ n: 1, source: { section: "Refund timing" } });
  });
  it("photo question answers about the photo", () => {
    expect(run("what is this attached-image").answer).toMatch(/In the photo/);
  });
});
