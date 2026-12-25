import { describe, expect, it } from "vitest";
import { buildFaceLookup, faceIndexForTriangle } from "./math";
import { buildPickMesh, rayBox, rayTriangle, raycastPickMesh } from "./picking";
import { boxSolid, cylinderSolid } from "./dev/synth";

describe("ray primitives", () => {
  it("rayTriangle hits both sides and misses outside", () => {
    // triangle in z = 0
    const tri = [0, 0, 0, 1, 0, 0, 0, 1, 0] as const;
    expect(rayTriangle(0.2, 0.2, 5, 0, 0, -1, ...tri)).toBeCloseTo(5, 12);
    expect(rayTriangle(0.2, 0.2, -5, 0, 0, 1, ...tri)).toBeCloseTo(5, 12); // back side
    expect(rayTriangle(0.8, 0.8, 5, 0, 0, -1, ...tri)).toBe(-1);
    expect(rayTriangle(0.2, 0.2, 5, 1, 0, 0, ...tri)).toBe(-1); // parallel
    expect(rayTriangle(0.2, 0.2, -5, 0, 0, -1, ...tri)).toBe(-1); // behind the origin
  });

  it("rayBox handles axis-parallel rays", () => {
    const b = [0, 0, 0, 1, 1, 1];
    expect(rayBox(0.5, 0.5, 5, Infinity, Infinity, -1, b, 0, Infinity, 0)).toBeCloseTo(4, 12);
    expect(rayBox(1.5, 0.5, 5, Infinity, Infinity, -1, b, 0, Infinity, 0)).toBe(Infinity);
    expect(rayBox(0.5, 0.5, 0.5, Infinity, Infinity, -1, b, 0, Infinity, 0)).toBe(0); // inside
    expect(rayBox(0.5, 0.5, 5, Infinity, Infinity, -1, b, 0, 3, 0)).toBe(Infinity); // beyond tMax
  });
});

describe("raycastPickMesh", () => {
  const box = boxSolid("@1:/b", [0, 0, 0], [70, 70, 70], 7, 3); // 294 faces of 10 x 10 mm, 18 triangles each
  const pm = buildPickMesh(box.positions, box.indices, box.faces);

  it("names the B-rep face and the exact display-mesh point", () => {
    const h = raycastPickMesh(pm, [15, 25, 200], [0, 0, -1]);
    expect(h).not.toBeNull();
    expect(h!.t).toBeCloseTo(130, 9);
    // top side is the second side (faces 50..98); column i = 1, row j = 2 -> 49 + 2*7 + 1 + 1
    expect(h!.face_index).toBe(49 + 2 * 7 + 1 + 1);
    // the triangle number agrees with the binary-search lookup used elsewhere
    expect(faceIndexForTriangle(buildFaceLookup(box.faces), h!.tri)).toBe(h!.face_index);
  });

  it("returns the nearest face and honours accept() (section)", () => {
    const near = raycastPickMesh(pm, [35, -100, 35], [0, 1, 0]);
    expect(near!.t).toBeCloseTo(100, 9);
    // reject everything with y < 50 (as a section would): the hit moves to the far wall at y = 70
    const far = raycastPickMesh(pm, [35, -100, 35], [0, 1, 0], Infinity, (t) => -100 + t >= 50);
    expect(far!.t).toBeCloseTo(170, 9);
    expect(far!.face_index).not.toBe(near!.face_index);
  });

  it("misses cleanly and respects tMax", () => {
    expect(raycastPickMesh(pm, [100, 100, 100], [0, 0, 1])).toBeNull();
    expect(raycastPickMesh(pm, [15, 25, 200], [0, 0, -1], 50)).toBeNull();
  });

  it("agrees with brute force on a cylinder from many directions", () => {
    const cyl = cylinderSolid("@1:/c", [0, 0, 0], 10, 30, 64, 4);
    const cp = buildPickMesh(cyl.positions, cyl.indices, cyl.faces);
    const lk = buildFaceLookup(cyl.faces);
    let seed = 3;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) * 2 - 1;
    for (let i = 0; i < 300; i++) {
      const o = [rnd() * 40, rnd() * 40, 15 + rnd() * 40];
      const tgt = [rnd() * 8, rnd() * 8, 15 + rnd() * 14];
      const d = [tgt[0] - o[0], tgt[1] - o[1], tgt[2] - o[2]];
      const n = Math.hypot(d[0], d[1], d[2]);
      const dir = [d[0] / n, d[1] / n, d[2] / n];
      let best = Infinity;
      let bestTri = -1;
      const P = cyl.positions;
      for (let k = 0; k < cyl.indices.length; k += 3) {
        const a = cyl.indices[k] * 3, b = cyl.indices[k + 1] * 3, c = cyl.indices[k + 2] * 3;
        const t = rayTriangle(o[0], o[1], o[2], dir[0], dir[1], dir[2], P[a], P[a + 1], P[a + 2], P[b], P[b + 1], P[b + 2], P[c], P[c + 1], P[c + 2]);
        if (t > 0 && t < best) {
          best = t;
          bestTri = k / 3;
        }
      }
      const h = raycastPickMesh(cp, o, dir);
      if (bestTri < 0) expect(h).toBeNull();
      else {
        expect(h!.t).toBeCloseTo(best, 9);
        expect(h!.face_index).toBe(faceIndexForTriangle(lk, bestTri));
      }
    }
  });

  it("treats a mesh without face ranges as unnamed (face_index null), never dropped", () => {
    const bare = buildPickMesh(box.positions, box.indices, []);
    const h = raycastPickMesh(bare, [15, 25, 200], [0, 0, -1]);
    expect(h).not.toBeNull();
    expect(h!.face_index).toBeNull();
  });
});
