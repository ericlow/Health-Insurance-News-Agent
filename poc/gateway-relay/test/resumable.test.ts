import { describe, expect, it } from "vitest";

import { closeAction, nextDelay } from "../src/resumable";

describe("closeAction", () => {
  it("resumes on network drops and transient codes", () => {
    for (const c of [1000, 1001, 1006, 4000, 4001, 4002, 4003, 4005, 4008]) {
      expect(closeAction(c)).toBe("resume");
    }
  });

  it("re-identifies when the session is gone", () => {
    expect(closeAction(4007)).toBe("identify");
    expect(closeAction(4009)).toBe("identify");
  });

  it("is fatal on auth / intent / config errors", () => {
    for (const c of [4004, 4010, 4011, 4012, 4013, 4014]) {
      expect(closeAction(c)).toBe("fatal");
    }
  });
});

describe("nextDelay", () => {
  it("grows from the current delay but caps", () => {
    expect(nextDelay(1000)).toBeGreaterThanOrEqual(1000);
    expect(nextDelay(30000)).toBeLessThanOrEqual(30000 * 1.2 + 1);
  });

  it("never drops below the base", () => {
    expect(nextDelay(10, 1000)).toBeGreaterThanOrEqual(1000);
  });
});
