import { describe, expect, it } from "vitest";
import { authHeaders, demoKey, envName } from "./demoKeys";

describe("demo keys", () => {
  it("maps app id to env var name", () => {
    expect(envName("support_bot")).toBe("VITE_DEMO_KEY_SUPPORT_BOT");
  });

  it("reads and trims the key", () => {
    expect(demoKey("support_bot", { VITE_DEMO_KEY_SUPPORT_BOT: " nr_abc \n" })).toBe("nr_abc");
  });

  it("missing or blank key is null", () => {
    expect(demoKey("support_bot", {})).toBeNull();
    expect(demoKey("support_bot", { VITE_DEMO_KEY_SUPPORT_BOT: "  " })).toBeNull();
  });

  it("each app gets its own key", () => {
    const env = { VITE_DEMO_KEY_SUPPORT_BOT: "a", VITE_DEMO_KEY_AR_ASSISTANT: "b" };
    expect(authHeaders("support_bot", env).Authorization).toBe("Bearer a");
    expect(authHeaders("ar_assistant", env).Authorization).toBe("Bearer b");
  });

  it("no key -> no Authorization header (backend answers 401 with a clear message)", () => {
    expect(authHeaders("venturexr_tutor", {})).toEqual({ "Content-Type": "application/json" });
  });
});
