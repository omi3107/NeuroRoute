import { describe, expect, it } from "vitest";
import { displayQuestion } from "../chat/attach";
import { fileKind, splitQuestion } from "./question";

describe("splitQuestion", () => {
  it("plain text has no file", () => {
    expect(splitQuestion("How do I reset my password?")).toEqual({ text: "How do I reset my password?" });
  });
  it("round-trips displayQuestion with text", () => {
    const q = displayQuestion("What is this?", { kind: "image", name: "pump.jpg", size: 1, dataUrl: "" });
    expect(splitQuestion(q)).toEqual({ text: "What is this?", file: "pump.jpg" });
  });
  it("file only", () => {
    const q = displayQuestion("", { kind: "document", name: "manual.pdf", size: 1, dataUrl: "" } as never);
    expect(splitQuestion(q)).toEqual({ text: "", file: "manual.pdf" });
  });
  it("a clip mark mid-line is left alone", () => {
    expect(splitQuestion("see 📎 here")).toEqual({ text: "see 📎 here" });
  });
});

describe("fileKind", () => {
  it("maps extensions", () => {
    expect(fileKind("a.PNG")).toBe("image");
    expect(fileKind("note.mp3")).toBe("audio");
    expect(fileKind("manual.pdf")).toBe("doc");
    expect(fileKind("noext")).toBe("doc");
  });
});
