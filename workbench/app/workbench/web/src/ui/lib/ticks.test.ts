import { describe, expect, it } from "vitest";
import { linear, niceDomain, niceStep, niceTicks, scaleBar, stepDecimals } from "./ticks";
import { fuzzyFilter, fuzzyScore } from "./fuzzy";

describe("niceStep", () => {
  it("rounds up to 1, 2, 2.5, 5 x 10^k", () => {
    expect(niceStep(0.7)).toBe(1);
    expect(niceStep(1.05)).toBe(2);
    expect(niceStep(2.2)).toBe(2.5);
    expect(niceStep(3)).toBe(5);
    expect(niceStep(7)).toBe(10);
    expect(niceStep(0.013)).toBeCloseTo(0.02, 12);
    expect(niceStep(0)).toBe(0);
    expect(niceStep(-1)).toBe(0);
  });
});

describe("niceTicks", () => {
  it("covers a degree range", () => {
    const { step, ticks } = niceTicks(0, 105, 6);
    expect(step).toBe(20);
    expect(ticks).toEqual([0, 20, 40, 60, 80, 100]);
  });
  it("handles negative mm ranges without float noise", () => {
    const { ticks } = niceTicks(-60, -0.5, 6);
    expect(ticks).toEqual([-60, -50, -40, -30, -20, -10]);
    const small = niceTicks(0, 0.3, 6).ticks;
    expect(small).toEqual([0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3]);
  });
  it("handles degenerate and reversed ranges", () => {
    expect(niceTicks(5, 5).ticks).toEqual([5]);
    expect(niceTicks(10, 0, 5).ticks[0]).toBe(0);
    expect(niceTicks(Number.NaN, 1).ticks).toEqual([]);
  });
  it("never produces -0", () => {
    const t = niceTicks(-1, 1, 4).ticks;
    expect(t.some((v) => Object.is(v, -0))).toBe(false);
  });
});

describe("stepDecimals / niceDomain / linear", () => {
  it("counts decimals", () => {
    expect(stepDecimals(20)).toBe(0);
    expect(stepDecimals(0.25)).toBe(2);
    expect(stepDecimals(0.05)).toBe(2);
  });
  it("pads and includes the floor", () => {
    const [lo, hi] = niceDomain([0.4, 1.2], [0.2]);
    expect(lo).toBeLessThanOrEqual(0.2);
    expect(hi).toBeGreaterThanOrEqual(1.2);
    expect(niceDomain([])).toEqual([0, 1]);
    const [a, b] = niceDomain([3, 3]);
    expect(a).toBeLessThan(3);
    expect(b).toBeGreaterThan(3);
  });
  it("maps linearly", () => {
    const f = linear(0, 10, 100, 200);
    expect(f(5)).toBe(150);
    expect(linear(1, 1, 0, 10)(1)).toBe(0);
  });
});

describe("scaleBar", () => {
  it("picks a 1/2/5 length near the target width", () => {
    const s = scaleBar(0.1, 100)!;
    expect(s.mm).toBe(10);
    expect(s.px).toBeCloseTo(100, 9);
    const t = scaleBar(0.3, 100)!;
    expect([20, 50]).toContain(t.mm);
    expect(scaleBar(0)).toBeNull();
  });
});

describe("fuzzy", () => {
  it("prefers direct and word-start matches", () => {
    const a = fuzzyScore("door", "swing_door")!;
    const b = fuzzyScore("door", "d_o_o_r")!;
    expect(a).toBeGreaterThan(b);
    expect(fuzzyScore("xyz", "door")).toBeNull();
    expect(fuzzyScore("", "anything")).toBe(0);
  });
  it("filters and ranks", () => {
    const items = ["Fit all", "Toggle edges", "Front view", "Open STEP file"];
    expect(fuzzyFilter(items, "fv", (x) => x)).toEqual(["Front view"]);
    expect(fuzzyFilter(items, "", (x) => x)).toEqual(items);
    expect(fuzzyFilter(items, "open", (x) => x)[0]).toBe("Open STEP file");
  });
});
