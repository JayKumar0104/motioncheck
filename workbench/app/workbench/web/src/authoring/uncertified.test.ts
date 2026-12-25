// P12-E4: a quarantined DFMA engine's word is never shown as a bare verdict.
import { describe, expect, it } from "vitest";
import { uncertifiedLabel } from "./dfma";

describe("uncertifiedLabel", () => {
  it("always says UNCERTIFIED and names the engine's word", () => {
    for (const v of ["PASS", "FAIL", "INCONCLUSIVE", "ERROR"]) {
      const l = uncertifiedLabel(v);
      expect(l.startsWith("UNCERTIFIED")).toBe(true);
      expect(l).toBe(`UNCERTIFIED · engine ${v}`);
      expect(l).not.toBe(v);
    }
  });
  it("the compact form still starts with UNCERTIFIED", () => {
    expect(uncertifiedLabel("INCONCLUSIVE", true)).toBe("UNCERTIFIED · INCONCL.");
    expect(uncertifiedLabel("PASS", true)).toBe("UNCERTIFIED · PASS");
  });
  it("never echoes unknown text", () => {
    expect(uncertifiedLabel("APPROVED")).toBe("UNCERTIFIED · engine none");
    expect(uncertifiedLabel(undefined)).toBe("UNCERTIFIED · engine none");
  });
});
