/** What the plot says at one position. It must never say more than is known: no measured value between two measured positions, no guarantee above
 * the proof or outside of it. The gap in these tests is one that is known everywhere (a part that passes a fixed one), so every guarantee can be held
 * against the real gap. */
import { describe, expect, it } from "vitest";
import { bound, doc, LID, LID_PROFILE, motion, PLUG, type Pt } from "../../test/motionFixture";
import { guaranteedAt, limitingView, readAt, readShown, sampledSeries } from "./chartData";
import { readingText } from "./chartText";

/** A pack passes a rib 0.2 mm beside it, from 4 mm on: the real gap at every position (lanes/mcux/e2e/EXPECTED.md). */
const real = (s: number) => (s < 4 ? Math.hypot(0.2, 4 - s) : s <= 20 ? 0.2 : Math.hypot(0.2, s - 20));

describe("guaranteed at least", () => {
  it("is nowhere above the real gap, however few positions were measured", () => {
    for (const step of [0.5, 1.7, 5]) {
      const at: Pt[] = [];
      for (let s = 0; s <= 25; s += step) at.push([s, real(s)]);
      const env = bound(at, Infinity);
      for (let s = 0; s <= at[at.length - 1][0]; s += 0.013) {
        const g = guaranteedAt(env, s)!;
        expect(g, `at ${s}, step ${step}`).toBeLessThanOrEqual(real(s) + 1e-9);
        expect(g).toBeGreaterThanOrEqual(0);
      }
    }
  });
  it("is nothing outside of what was looked at, and without an envelope", () => {
    const env: Pt[] = [[2, 1], [5, 0.5]];
    expect([guaranteedAt(env, 1.999), guaranteedAt(env, 5.001), guaranteedAt(null, 3), guaranteedAt([], 3)]).toEqual([null, null, null, null]);
    expect(guaranteedAt(env, 5)).toBe(0.5);
  });
  it("where two values stand at one position, takes the lower", () => {
    expect(guaranteedAt([[0, 1], [3, 0.9], [3, 0.2], [6, 1]], 3)).toBe(0.2);
  });
});

describe("a reading", () => {
  const m = motion();
  const lim = limitingView(m);
  const s = sampledSeries(m).find((x) => x.limiting)!;
  const read = (v: number, reach?: number) => readAt(m, s, lim.envelope, 0.3, v, reach);
  it("has a measured value only where one was measured", () => {
    const between = read(9.5);
    expect(between.measured).toBeNull();
    expect(between.missing).toBeNull(); // a guarantee below the requirement is not a missing gap: the real one may be larger
    expect(between.guaranteed!).toBeLessThan(0.3 + 0.21);
    expect(readingText(m, between).find((x) => x.label === "Measured")!.value).toBe("not at this position");
    expect(read(10).measured).toMatchObject({ at: 10, mm: 0, above: false });
    expect(read(18.0).missing).toBeNull(); // 1 mm is more than is needed
  });
  it("within reach of the pointer it is the nearest measured position, and says which", () => {
    const r = read(9.97, 0.1);
    expect([r.at, r.measured?.at]).toEqual([10, 10]);
    expect(read(9.5, 0.1).at).toBe(9.5);
  });
  it("above what the checker measures exactly it gives that limit, never the recorded value", () => {
    const far = LID_PROFILE.find((p) => p[1] > 1.305)![0];
    const r = read(far);
    expect(r.measured!.above).toBe(true);
    const w = readingText(m, r).find((x) => x.label === "Measured")!.value;
    expect(w).toBe("more than 1.305 mm");
    expect(r.measured!.mm).toBeGreaterThan(1.305);
  });
  it("without a certificate it guarantees nothing", () => {
    const f = doc().motions[0];
    f.curve = { ...f.curve!, available: false, envelope: undefined };
    const r = readAt(f, s, limitingView(f).envelope, 0.3, 10);
    expect(r.guaranteed).toBeNull();
    expect(readingText(f, r, true).some((x) => /Guaranteed/.test(x.label))).toBe(false);
  });
});

/** Found by the lead in the first pictures: beside "too close" stood the guaranteed gap of ANOTHER pair. Every figure of one reading is one pair's. */
describe("whose gap is read out", () => {
  // where the fixture's own profiles are below 0.3 mm
  const TOO_CLOSE = { lo: 1.78, hi: 8.125, kind: "violation" as const, pair: PLUG, scope: "operation" as const, json_path: "v0" };
  const OVERLAP = { lo: 9.7, hi: 17.3, kind: "violation" as const, pair: LID, scope: "operation" as const, json_path: "v1" };
  const m = motion();
  m.tracks = { ...m.tracks, certified: [TOO_CLOSE, OVERLAP] };
  const at = (v: number, shown: string[] | null = null) => readShown(m, v, shown, 1e-6);
  it("at the first violation it is the pair that is too close, with its own measured gap and no other pair's guarantee", () => {
    const r = at(1.78, PLUG);
    expect(r.pair).toEqual(PLUG);
    expect(r.measured!.mm).toBe(0.295);
    expect(r.guaranteed).toBeNull();
    expect(r.required).toBe(0.3);
    const words = readingText(m, r).map((x) => `${x.label} ${x.value}`).join(" | ");
    expect(words).not.toContain("Guaranteed");
    expect(words).toContain("Checker too close");
  });
  it("under the pointer, inside a stretch, it is the pair of that stretch; elsewhere the tightest one", () => {
    expect([at(5).pair, at(12).pair, at(19).pair]).toEqual([PLUG, LID, LID]);
    expect(at(19).guaranteed).not.toBeNull();
  });
  it("what the checker states of one pair is never read out for another", () => {
    expect(at(5, LID).states).toEqual([]);
    expect(at(5, PLUG).states).toEqual(["violation"]);
  });
  it("a guaranteed gap never stands beside a stretch of the same pair that contradicts it", () => {
    for (let v = 0; v <= 20; v += 0.05) {
      const r = at(v);
      if (r.states.includes("violation") && r.guaranteed !== null) expect(r.guaranteed, `at ${v}`).toBeLessThanOrEqual(0.3 + 1e-9);
    }
  });
  it("a gap measured by the Workbench is not called \"now\" when the server is gone", () => {
    const r = { ...at(1.9, PLUG), measured: null };
    const row = (live: boolean) => readingText(m, r, false, { mm: 0.25, overlap: false, live }).map((x) => x.label);
    expect(row(true)).toContain("Measured now");
    expect(row(false)).toContain("Measured earlier");
    expect(row(false)).not.toContain("Measured now");
  });
  it("a gap of 0 names no missing figure: how far two parts are inside each other is not a distance", () => {
    const r = at(12);
    expect(r.measured === null || r.missing === null).toBe(true);
    const zero = at(10);
    expect([zero.measured!.mm, zero.missing]).toEqual([0, null]);
    expect(readingText(m, zero).some((x) => x.label === "Missing")).toBe(false);
  });
});
