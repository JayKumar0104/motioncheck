import { describe, expect, it } from "vitest";
import {
  basename,
  dirname,
  fmtBytes,
  fmtDeg,
  fmtDuration,
  fmtMm,
  fmtNum,
  fmtParam,
  fmtVerdict,
  fmtXyz,
  magnitudeDigits,
  MINUS,
  solidShort,
  verdictKey,
} from "./format";

describe("fmtMm", () => {
  it("defaults to 3 decimals with the unit", () => {
    expect(fmtMm(0.4)).toBe("0.400 mm");
    expect(fmtMm(12)).toBe("12.000 mm");
    expect(fmtMm(0)).toBe("0.000 mm");
  });
  it("uses a real minus sign", () => {
    expect(fmtMm(-0.2)).toBe(`${MINUS}0.200 mm`);
    expect(fmtMm(-0.2)).not.toContain("-");
  });
  it("signs margins", () => {
    expect(fmtMm(0.4, { signed: true })).toBe("+0.400 mm");
    expect(fmtMm(-0.2, { signed: true })).toBe(`${MINUS}0.200 mm`);
    expect(fmtMm(0, { signed: true })).toBe("0.000 mm");
  });
  it("keeps a tiny negative margin visibly negative, but not float noise on plain values", () => {
    expect(fmtMm(-1e-9, { signed: true })).toBe(`${MINUS}0.000 mm`);
    expect(fmtMm(-1e-12)).toBe("0.000 mm");
    expect(fmtXyz([-1e-12, 0, 28])).toBe("0.000, 0.000, 28.000 mm");
  });
  it("preserves source precision up to 6 decimals without padding", () => {
    expect(fmtMm(27.805176)).toBe("27.805176 mm");
    expect(fmtMm(0.14375)).toBe("0.14375 mm");
    expect(fmtMm(0.1234567)).toBe("0.123457 mm");
    expect(fmtMm(0.1 + 0.2)).toBe("0.300 mm");
  });
  it("honours fixed decimals", () => {
    expect(fmtMm(27.805176, { decimals: 2 })).toBe("27.81 mm");
    expect(fmtMm(1, { decimals: 0 })).toBe("1 mm");
  });
  it("shows a dash for missing values", () => {
    expect(fmtMm(null)).toBe("—");
    expect(fmtMm(undefined)).toBe("—");
    expect(fmtMm(Number.NaN)).toBe("—");
  });
  it("handles infinities", () => {
    expect(fmtMm(Infinity)).toBe("∞ mm");
    expect(fmtMm(-Infinity)).toBe(`${MINUS}∞ mm`);
  });
});

describe("fmtDeg / fmtParam", () => {
  it("formats degrees", () => {
    expect(fmtDeg(105)).toBe("105.000°");
    expect(fmtDeg(-3.5)).toBe(`${MINUS}3.500°`);
    expect(fmtDeg(37.123456)).toBe("37.123456°");
  });
  it("dispatches on the unit", () => {
    expect(fmtParam(52.5, "deg")).toBe("52.500°");
    expect(fmtParam(-60, "mm")).toBe(`${MINUS}60.000 mm`);
    expect(fmtParam(3, "rev")).toBe("3.000 rev");
  });
});

describe("magnitudeDigits", () => {
  it("respects min and max decimals", () => {
    expect(magnitudeDigits(1.5, 0, 6)).toBe("1.5");
    expect(magnitudeDigits(2, 0, 6)).toBe("2");
    expect(magnitudeDigits(2, 2, 6)).toBe("2.00");
  });
});

describe("fmtNum / fmtXyz", () => {
  it("formats points", () => {
    expect(fmtXyz([100, 42.6, -50])).toBe(`100.000, 42.600, ${MINUS}50.000 mm`);
    expect(fmtXyz(null)).toBe("—");
  });
  it("signs plain numbers when asked", () => {
    expect(fmtNum(1.25, { signed: true })).toBe("+1.250");
  });
});

describe("fmtVerdict / verdictKey", () => {
  it("labels verdicts", () => {
    expect(fmtVerdict("NOT_RUN")).toBe("NOT RUN");
    expect(fmtVerdict("PASS")).toBe("PASS");
    expect(fmtVerdict(null)).toBe("n/a");
    expect(fmtVerdict("weird")).toBe("weird");
  });
  it("never maps an unknown string to PASS", () => {
    expect(verdictKey("pass")).toBe("NOT_RUN");
    expect(verdictKey("ERROR")).toBe("ERROR");
    expect(verdictKey(undefined)).toBe("NOT_RUN");
  });
});

describe("fmtBytes / fmtDuration", () => {
  it("formats sizes", () => {
    expect(fmtBytes(512)).toBe("512 B");
    expect(fmtBytes(1536)).toBe("1.5 KiB");
    expect(fmtBytes(30 * 1024 * 1024)).toBe("30 MiB");
    expect(fmtBytes(-1)).toBe("—");
  });
  it("formats durations", () => {
    expect(fmtDuration(0.85)).toBe("850 ms");
    expect(fmtDuration(4.25)).toBe("4.25 s");
    expect(fmtDuration(12.44)).toBe("12.4 s");
    expect(fmtDuration(185)).toBe("3 min 05 s");
    expect(fmtDuration(3720)).toBe("1 h 02 min");
    expect(fmtDuration(null)).toBe("—");
  });
});

describe("paths and keys", () => {
  it("splits paths", () => {
    expect(basename("/a/b/c.step")).toBe("c.step");
    expect(dirname("/a/b/c.step")).toBe("/a/b");
    expect(dirname("/c.step")).toBe("/");
    expect(basename("")).toBe("");
  });
  it("shortens solid keys", () => {
    expect(solidShort("@1:door")).toBe("door");
    expect(solidShort("@2:lid/screw")).toBe("2:lid/screw");
    expect(solidShort("@env:driver")).toBe("env:driver");
    expect(solidShort("plain")).toBe("plain");
  });
});
