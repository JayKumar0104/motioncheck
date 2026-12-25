import { describe, expect, it } from "vitest";
import { apply, compose, rotation, scenePoses, translation } from "./poses";
import type { Motion } from "./contract";

describe("poses", () => {
  it("rotation is right-handed about the axis through the point", () => {
    const m = rotation([125, -2, 0], [0, 0, 1], 90);
    const p = apply(m, [126, -2, 5]); // 1 mm along +X from the axis -> +Y after +90 deg about +Z
    expect(p[0]).toBeCloseTo(125, 12);
    expect(p[1]).toBeCloseTo(-1, 12);
    expect(p[2]).toBeCloseTo(5, 12);
  });

  it("matches the server's Mat4 for the enclosure failure angle (values from workbench/server/poses.py)", () => {
    const m = rotation([125, -2, 0], [0, 0, 1], 17.205734);
    // cos/sin of 17.205734 deg
    const c = Math.cos((17.205734 * Math.PI) / 180);
    const s = Math.sin((17.205734 * Math.PI) / 180);
    expect(m[0]).toBeCloseTo(c, 14);
    expect(m[1]).toBeCloseTo(-s, 14);
    expect(m[4]).toBeCloseTo(s, 14);
    expect(m[3]).toBeCloseTo(125 - (c * 125 - s * -2), 10);
  });

  it("translation normalises the direction", () => {
    const m = translation([0, 0, 2], 3);
    expect(apply(m, [1, 1, 1])).toEqual([1, 1, 4]);
  });

  it("scenePoses composes the motion after the state pose", () => {
    const motion: Motion = {
      id: "m",
      finding_id: "f",
      kind: "translation",
      moving: ["@1:a"],
      translation: { direction: [1, 0, 0], from_mm: 0, to_mm: 10 },
      param: { name: "t", unit: "mm", min: 0, max: 10, convention: "" },
      state: { present: "*", removed: [], posed: [{ solids: ["@1:a", "@1:b"], mat4: translation([0, 1, 0], 2) }] },
      tracks: { certified: [], sampled: [] },
      witness_poses: [],
    };
    const p = scenePoses(motion, 5);
    expect(apply(p["@1:a"], [0, 0, 0])).toEqual([5, 2, 0]);
    expect(apply(p["@1:b"], [0, 0, 0])).toEqual([0, 2, 0]);
    expect(compose(translation([1, 0, 0], 1), translation([1, 0, 0], 1))[3]).toBe(2);
  });
});

describe("scenePoses with base_poses", () => {
  it("composes the motion after base_poses for moving solids (origin offset)", () => {
    const motion: Motion = {
      id: "m",
      finding_id: "f",
      kind: "translation",
      moving: ["@1:a"],
      translation: { direction: [0, 0, -1], from_mm: -5, to_mm: 0 },
      param: { name: "s", unit: "mm", min: -5, max: 0, convention: "" },
      base_poses: { "@1:a": translation([1, 0, 0], 10) },
      state: { present: "*", removed: [], posed: [] },
      tracks: { certified: [], sampled: [] },
      witness_poses: [],
    };
    const p = scenePoses(motion, -2);
    expect(apply(p["@1:a"], [0, 0, 0])).toEqual([10, 0, 2]);
  });
});
