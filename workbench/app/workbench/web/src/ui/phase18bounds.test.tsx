/**
 * Phase 18 (D23, W1): a number that is called certified, proven, "≥", "at least" or "more than" is never above what is proven, in
 * no view and with no number of decimals. (What the server hands over is tested in workbench/tests/test_phase18_bounds.py.)
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Finding } from "../contract";
import { fmtLower, fmtLowerMm, fmtNum, MINUS } from "../format";
import { useStore } from "../store";
import { marginText } from "../store/logic";
import { doc, LID, model, motion, oneRow } from "../test/motionFixture";
import { fmtEvidence, fmtTogether, marginMeasures } from "../workflow/product";
import { BOUND_STROKE, boundPath, limitingView } from "./dock/chartData";
import { aboveText, boundTip } from "./dock/chartText";
import { MotionChart } from "./dock/MotionChart";
import { FindingsPanel } from "./right/FindingsPanel";

vi.mock("../store/store", async (importOriginal) => {
  const m = await importOriginal<typeof import("../store/store")>();
  const now = (select?: (s: unknown) => unknown) => (select ? select(m.useStore.getState()) : m.useStore.getState());
  return { ...m, useStore: Object.assign(now, m.useStore) };
});
const blank = useStore.getState();
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

/** A printed or a JS number as an exact integer of 1e-30. */
function exact(x: string | number): bigint {
  const [m, e = "0"] = String(x).replace(MINUS, "-").replace("+", "").split("e");
  const [ip, fp = ""] = m.replace("-", "").split(".");
  const v = BigInt(ip + fp) * 10n ** BigInt(30 - fp.length + Number(e));
  return m.startsWith("-") ? -v : v;
}

describe("fmtLower", () => {
  it("rounds down, also below 0", () => {
    expect(fmtLower(0.5126, { decimals: 3 })).toBe("0.512");
    expect(fmtNum(0.5126, { decimals: 3 })).toBe("0.513"); // a measured one: to nearest
    expect(fmtLower(-0.1000004, { decimals: 6 })).toBe(`${MINUS}0.100001`);
    expect(fmtLower(-0.1000004, { decimals: 1 })).toBe(`${MINUS}0.2`);
    expect(fmtLower(300.0000049)).toBe("300.000004");
    expect(fmtLower(0.9999999, { decimals: 0 })).toBe("0");
    expect(fmtLower(-1e-7)).toBe(`${MINUS}0.000001`);
    expect(fmtLower(1e-7)).toBe("0.000");
  });
  it("takes the decimal that was written, not the double behind it", () => {
    for (const s of ["0.3", "1.1", "2.675", "1.005", "0.312358", "4.35", "1234567.891234"]) expect(fmtLower(Number(s), { minDecimals: 0 })).toBe(s);
  });
  it("prints like any other length", () => {
    expect(fmtLowerMm(0.4, { signed: true })).toBe("+0.400 mm");
    expect(fmtLowerMm(-2.5, { signed: true })).toBe(`${MINUS}2.500 mm`);
    expect(fmtLowerMm(0, { signed: true })).toBe("0.000 mm");
    expect(fmtLowerMm(-0)).toBe("0.000 mm");
    expect(fmtLower(2, { minDecimals: 0 })).toBe("2");
    expect(fmtLowerMm(null)).toBe("—");
    expect(fmtLowerMm(undefined)).toBe("—");
    expect(fmtLower(-Infinity)).toBe(`${MINUS}∞`);
  });
  it("is never above the number and never a whole last step below it", () => {
    let seed = 18;
    const next = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
    for (let i = 0; i < 4000; i++) {
      const v = (next() - 0.4) * 10 ** Math.floor(next() * 14 - 7);
      const n = Math.floor(next() * 9);
      const d = exact(v) - exact(fmtLower(v, { decimals: n }));
      expect(d >= 0n && d < 10n ** BigInt(30 - n), `${v} with ${n}`).toBe(true);
    }
  });
});

describe("the evidence list of the workflow", () => {
  const margin = { value_mm: 0.7126, requirement_mm: 0.2, margin_mm: 0.5126, proved_mm: 0.512599 } as Finding["margin"];
  it("names the certified margin and rounds it down when all numbers share few decimals", () => {
    const by = Object.fromEntries(fmtEvidence(marginMeasures({ ...margin, proved_mm: 0.5126 })).measured.map((m) => [m.name, m.text]));
    expect(by).toEqual({ value: "0.713 mm", requirement: "0.200 mm", margin: "0.513 mm", "certified margin ≥": "0.512 mm" });
    const own = fmtEvidence(marginMeasures(margin)).measured.find((m) => m.name === "certified margin ≥")!.text;
    expect(exact(own.replace(" mm", "")) <= exact(0.512599)).toBe(true);
  });
  it("a margin that is itself a bound is one here, too; not one that nothing vouches for", () => {
    const out = { margin_mm: 1.9249496, kind: "at_least" } as Finding["margin"];
    expect(marginMeasures({ ...out, proved_mm: 1.9249496 }).map((m) => [m.name, m.bound])).toEqual([
      ["margin ≥", "lower"],
      ["certified margin ≥", "lower"],
    ]);
    expect(marginMeasures({ ...out, proved_withheld: "no run" }).map((m) => [m.name, m.bound])).toEqual([["margin", undefined]]);
  });
  it("keeps measured values to nearest, and different values apart", () => {
    expect(fmtTogether([0.19996, 0.2], "mm")).toEqual(["0.19996 mm", "0.20000 mm"]);
    expect(fmtTogether([0.1996, 0.1996], null, 3, 6, [true, false])).toEqual(["0.199", "0.200"]);
    expect(fmtTogether([0.1996, 0.1999], null, 3, 6, [true, true])).toEqual(["0.1996", "0.1999"]);
  });
});

describe("one line for a margin", () => {
  it("says ≥ only for a bound that stands", () => {
    const m = { margin_mm: 1.9249507, kind: "at_least" } as Finding["margin"];
    expect(marginText({ verdict: "PASS", margin: { ...m, proved_mm: 1.92495 } as never })).toBe("≥ +1.92495 mm");
    expect(marginText({ verdict: "PASS", margin: { ...m, proved_mm: 1.92495, searched: true } as never }) ?? "").not.toContain("≥");
    expect(marginText({ verdict: "PASS", margin: { ...m, proved_withheld: "it is a copy" } as never }) ?? "").not.toContain("≥");
    expect(marginText(oneRow({ verdict: "PASS" } as Finding, { value_mm: 0.6123587, requirement_mm: 0.3, margin_mm: 0.3123587, pair: LID }))).toBe("+0.312359 mm");
    expect(marginText(undefined)).toBeNull();
  });
});

describe("the finding panel", () => {
  const show = (margin: object) => {
    const d = doc(motion({ first: null }));
    d.findings[0] = oneRow(d.findings[0], margin);
    useStore.setState({
      docs: [d], activeDocPath: d.source.path, activeFindingId: d.findings[0].id, activeMotionId: d.motions[0].id, stale: {},
      model: { key: "k", files: ["/work/a.step"], info: model(["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:housing"]), meshes: [] },
    });
    return renderToStaticMarkup(<FindingsPanel />).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");
  };
  it("cuts a certified margin off, and rounds a measured one", () => {
    const w = show({ value_mm: 0.5123588, requirement_mm: 0.2000004, margin_mm: 0.3123584, proved_mm: 0.3123584 });
    expect(w).toContain("measured 0.512359 mm");
    expect(w).toContain("certified margin ≥ +0.312358 mm");
    expect(show({ proved_mm: -0.1000004 })).toContain(`certified margin ≥ ${MINUS}0.100001 mm`);
    expect(show({ pair_bound: { distance_mm: 0.7123587, pair: ["@1:lid", "@1:boss"] } })).toContain("proven distance ≥ 0.712358 mm");
  });
  it("calls the margin of pairs that were left out a bound", () => {
    const w = show({ value_mm: undefined, margin_mm: 1.9249507, proved_mm: 1.9249507, kind: "at_least" });
    expect(w).toContain("remaining, at least +1.92495 mm");
    const foreign = show({ value_mm: undefined, margin_mm: 1.92495, kind: "at_least", proved_withheld: "it is a copy" });
    expect(foreign).not.toMatch(/at least|≥/);
  });
});

describe("the plot", () => {
  it("draws the bound unrounded and with its stroke below it", () => {
    const x = (v: number) => 50 + v * 31.7;
    const y = (v: number) => 90 - v * 63.3;
    const points: [number, number][] = [[0, 0.123456], [0.0317, 0.0917561], [1, 1.0600561]];
    const at = [...boundPath(points, x, y).matchAll(/[ML]([^,]*),([^ML]*)/g)].map((p) => [Number(p[1]), Number(p[2])]);
    points.forEach((p, i) => {
      expect(at[i][0]).toBe(x(p[0]));
      expect(at[i][1] - BOUND_STROKE / 2).toBeGreaterThanOrEqual(y(p[1]) - 1e-9); // the upper edge: not above the bound
    });
  });
  it("is what the chart uses", () => {
    const d = doc(motion());
    useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: d.findings[0].id, activeMotionId: d.motions[0].id });
    const line = renderToStaticMarkup(<MotionChart />).match(/<path[^>]*data-testid="limiting-bound"[^>]*>/)![0];
    expect(line).toContain(`stroke-width="${BOUND_STROKE}"`);
    const ys = [...line.match(/ d="([^"]*)"/)![1].matchAll(/,([^ML]*)/g)].map((p) => Number(p[1]));
    const zero = Math.max(...ys);
    expect(d.motions[0].curve!.envelope!.some((p) => p[1] === 0)).toBe(true);
    expect(zero).toBeCloseTo(80 - 4 + BOUND_STROKE / 2, 9); // 0 mm is 4 px above the lower edge of an 80 px plot
  });
  it("says \"more than\" no higher than the limit", () => {
    expect(aboveText(1.2050006)).toBe("more than 1.205 mm");
    expect(aboveText(1000.4567008)).toBe("more than 1000.4567 mm");
    const m = motion();
    m.curve = { ...m.curve!, lowered_mm: 0.000001207 };
    expect(boundTip(m, limitingView(m), (k) => k)).toContain("It is drawn 0.000001207 mm below the recorded values");
  });
});
