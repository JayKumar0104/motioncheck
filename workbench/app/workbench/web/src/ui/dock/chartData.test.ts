import { describe, expect, it } from "vitest";
import type { Motion } from "../../contract";
import {
  envelopeName,
  limitingPair,
  motionFloors,
  nearest,
  plotDomain,
  plotYDomain,
  probeMinimum,
  probeSeries,
  sampledSeries,
} from "./chartData";

const motion = (p: Partial<Motion> = {}): Motion =>
  ({
    id: "m",
    finding_id: "op",
    kind: "translation",
    moving: ["@1:module"],
    translation: { direction: [0, 0, -1], from_mm: -27, to_mm: 0 },
    param: { name: "s", unit: "mm", min: -27, max: 0, convention: "" },
    tracks: {
      certified: [],
      sampled: [
        { value: -26, distance_mm: 1, pair: ["@1:module", "@1:housing"], source: "checker_evaluated" },
        { value: -27, distance_mm: 2, pair: ["@1:module", "@1:cable_clip"], source: "checker_evaluated" },
        { value: -26.5, distance_mm: 1.5, pair: ["@1:module", "@1:cable_clip"], source: "checker_evaluated" },
      ],
      envelope_pair: ["@1:module", "@1:cable_clip"],
    },
    witness_poses: [],
    ...p,
  }) as Motion;

describe("chart data", () => {
  it("groups samples by pair with the limiting pair first, sorted by value", () => {
    const s = sampledSeries(motion());
    expect(s.map((x) => x.key)).toEqual(["@1:module | @1:cable_clip", "@1:module | @1:housing"]);
    expect(s[0].limiting).toBe(true);
    expect(s[0].points).toEqual([
      [-27, 2],
      [-26.5, 1.5],
    ]);
    expect(limitingPair(motion())).toEqual(["@1:module", "@1:cable_clip"]);
  });
  it("marks a lone series as limiting", () => {
    const m = motion({
      tracks: { certified: [], sampled: [{ value: 0, distance_mm: 1, source: "checker_evaluated" }] },
    });
    expect(sampledSeries(m)[0].limiting).toBe(true);
  });
  it("builds probe series and their minimum", () => {
    const samples = [
      {
        value: 1,
        distance_mm: 3,
        pair: ["a", "b"] as [string, string],
        point_a_mm: [0, 0, 0] as [number, number, number],
        point_b_mm: [0, 0, 0] as [number, number, number],
      },
      {
        value: 1,
        distance_mm: 2,
        pair: ["a", "c"] as [string, string],
        point_a_mm: [0, 0, 0] as [number, number, number],
        point_b_mm: [0, 0, 0] as [number, number, number],
      },
      {
        value: 0,
        distance_mm: 5,
        pair: ["a", "b"] as [string, string],
        point_a_mm: [0, 0, 0] as [number, number, number],
        point_b_mm: [0, 0, 0] as [number, number, number],
      },
    ];
    expect(probeSeries(samples).length).toBe(2);
    expect(probeMinimum(samples)).toEqual([
      [0, 5],
      [1, 2],
    ]);
  });
  it("draws the required gap of the tightest pair from its own row, piece by piece, and nobody else's", () => {
    const pair = ["a", "b"], row = (o: object) => motion({ limiting: { value: 1, pair, json_path: "x" }, pairs: [{ id: "p", pair, roles: ["limiting"], evaluated: true, json_path: "x", ...o }], param: { name: "t", unit: "mm", min: 0, max: 10, convention: "" } } as never);
    expect(motionFloors(row({ requirement_mm: 0.3 }))).toEqual([{ lo: 0, hi: 10, mm: 0.3 }]);
    // a lift-off asks for less near its seat, and only against the part it sits on: there the two limits differ, and no line is drawn for both
    const up = (low: number) => ({ ...row({}), pairs: undefined, limits: [{ lo: 0, hi: 0.5, mm: low, against: "base" }, { lo: 0.5, hi: 99, mm: 0.3, against: "base" }, { lo: 0, hi: 99, mm: 0.3, against: "others" }] }) as unknown as Motion;
    expect(motionFloors(up(0.04))).toEqual([{ lo: 0.5, hi: 10, mm: 0.3 }]);
    expect(motionFloors(up(0.3))).toEqual([{ lo: 0, hi: 10, mm: 0.3 }]);
    expect(motionFloors(row({ requirement_mm: null }))).toEqual([]);
    expect(motionFloors({ ...row({}), floor: { mm: 0.04, stage: "near_seat", pair, json_path: "x" } })).toEqual([]); // a stage's floor is no line over the whole way
    expect(motionFloors({ ...row({}), floor: { mm: 0.3, pair, json_path: "x" } })).toHaveLength(1);
    expect(motionFloors({ ...row({}), floor: { mm: 0.3, pair: ["a", "c"], json_path: "x" } })).toEqual([]);
  });
  it("puts the floor clear of zero in the near-floor range", () => {
    expect(plotYDomain([0, 0.1, 13], 0.3, "near")).toEqual([0, 2]);
    expect(plotYDomain([0, 13], 0.3, "full")[1]).toBeGreaterThanOrEqual(13);
    expect(plotYDomain([0, 0.4], 0.05, "near")).toEqual([0, 1]);
    expect(plotYDomain([0.5, 0.6], null, "near")[0]).toBe(0);
  });
  it("goes below zero only for negative values", () => {
    expect(plotYDomain([0.2, 1], 0.2, "near")[0]).toBe(0);
    expect(plotYDomain([-0.3, 1], 0.2, "near")[0]).toBeLessThan(-0.29);
  });
  it("includes zero and the floor in the y domain", () => {
    const [lo, hi] = plotDomain(sampledSeries(motion()), [], undefined, 0.3);
    expect(lo).toBeLessThanOrEqual(0);
    expect(hi).toBeGreaterThanOrEqual(2);
  });
  it("finds the nearest point", () => {
    const pts: [number, number][] = [
      [0, 1],
      [1, 2],
      [2, 3],
    ];
    expect(nearest(pts, 1.4)).toEqual([1, 2]);
    expect(nearest(pts, 5)).toEqual([2, 3]);
    expect(nearest([], 1)).toBeNull();
  });
  it("detects declared tool envelopes", () => {
    expect(envelopeName(motion({ moving: ["@env:driver"] }))).toBe("driver");
    expect(envelopeName(motion({ envelope: { name: "probe" } }))).toBe("probe");
    expect(envelopeName(motion())).toBeNull();
  });
});
