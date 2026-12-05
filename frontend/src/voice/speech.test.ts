import { describe, expect, it } from "vitest";
import { errorMessage, getRecognition, joinTranscript, type ResultLike } from "./speech";

const res = (text: string, isFinal: boolean): ResultLike => ({ isFinal, 0: { transcript: text } });

describe("getRecognition", () => {
  it("uses the standard constructor when present", () => {
    class Std {}
    expect(getRecognition({ SpeechRecognition: Std })).toBe(Std);
  });
  it("falls back to the webkit prefix (Chrome, Edge, Safari)", () => {
    class Wk {}
    expect(getRecognition({ webkitSpeechRecognition: Wk })).toBe(Wk);
  });
  it("is null when the browser has no speech recognition (Firefox)", () => {
    expect(getRecognition({})).toBeNull();
  });
});

describe("joinTranscript", () => {
  it("splits final words from words still being heard", () => {
    const out = joinTranscript([res("what is the ", true), res("capital of", false)]);
    expect(out).toEqual({ final: "what is the", interim: "capital of" });
  });
  it("joins several final pieces with single spaces", () => {
    const out = joinTranscript([res(" hello ", true), res("world", true)]);
    expect(out).toEqual({ final: "hello world", interim: "" });
  });
  it("is empty for no results", () => {
    expect(joinTranscript([])).toEqual({ final: "", interim: "" });
  });
});

describe("errorMessage", () => {
  it("explains a blocked microphone", () => {
    expect(errorMessage("not-allowed")).toMatch(/microphone/i);
  });
  it("explains silence", () => {
    expect(errorMessage("no-speech")).toMatch(/no speech/i);
  });
  it("falls back to the raw code", () => {
    expect(errorMessage("weird")).toContain("weird");
  });
});
