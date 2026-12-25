import { describe, expect, it } from "vitest";
import { Matrix4, Vector3 } from "three";
import type { FaceRange } from "../contract";
import { rotation, translation } from "../poses";
import {
  anglesFromDirection,
  boxCorners,
  buildFaceLookup,
  clipPlaneCoefficients,
  cross,
  distanceForViewHeight,
  faceIndexForTriangle,
  fitPoints,
  formatMm,
  isClipped,
  lerpAngle,
  mat4ToThree,
  rotateAbout,
  STANDARD_VIEWS,
  viewBasis,
  viewHeightForDistance,
  zoomAbout,
  type V3,
} from "./math";

const close = (a: readonly number[], b: readonly number[], d = 12) => a.forEach((v, i) => expect(v).toBeCloseTo(b[i], d));

describe("face lookup (triangle -> face_index)", () => {
  // three faces, out of order, one empty (failed triangulation keeps its entry with count 0)
  const faces: FaceRange[] = [
    { face_index: 2, start: 6, count: 9, surface: "plane" }, // triangles 2..4
    { face_index: 1, start: 0, count: 6, surface: "plane" }, // triangles 0..1
    { face_index: 3, start: 15, count: 0, surface: "bspline" },
    { face_index: 4, start: 15, count: 3, surface: "cylinder" }, // triangle 5
  ];
  const lk = buildFaceLookup(faces);

  it("maps every triangle to its 1-based face", () => {
    expect([0, 1, 2, 3, 4, 5].map((t) => faceIndexForTriangle(lk, t))).toEqual([1, 1, 2, 2, 2, 4]);
  });

  it("returns null outside every range and skips empty faces", () => {
    expect(faceIndexForTriangle(lk, 6)).toBeNull();
    expect(faceIndexForTriangle(lk, -1)).toBeNull();
    expect([...lk.face]).not.toContain(3);
  });

  it("handles gaps between ranges", () => {
    const g = buildFaceLookup([
      { face_index: 7, start: 0, count: 3, surface: "plane" },
      { face_index: 9, start: 9, count: 3, surface: "plane" },
    ]);
    expect(faceIndexForTriangle(g, 0)).toBe(7);
    expect(faceIndexForTriangle(g, 1)).toBeNull();
    expect(faceIndexForTriangle(g, 2)).toBeNull();
    expect(faceIndexForTriangle(g, 3)).toBe(9);
  });

  it("is fast on a large solid", () => {
    const many: FaceRange[] = [];
    for (let i = 0; i < 5000; i++) many.push({ face_index: i + 1, start: i * 30, count: 30, surface: "plane" });
    const big = buildFaceLookup(many);
    for (let t = 0; t < 50000; t += 7) expect(faceIndexForTriangle(big, t)).toBe(Math.floor(t / 10) + 1);
  });
});

describe("standard views (Z up)", () => {
  const back = (v: keyof typeof STANDARD_VIEWS) => viewBasis(STANDARD_VIEWS[v].az, STANDARD_VIEWS[v].el).back;

  it("front looks along +Y, back along -Y, right along -X, left along +X", () => {
    close(back("front"), [0, -1, 0]);
    close(back("back"), [0, 1, 0]);
    close(back("right"), [1, 0, 0]);
    close(back("left"), [-1, 0, 0]);
  });

  it("top looks along -Z with +Y up on screen; bottom along +Z", () => {
    const t = viewBasis(STANDARD_VIEWS.top.az, STANDARD_VIEWS.top.el);
    close(t.back, [0, 0, 1]);
    close(t.up, [0, 1, 0]);
    close(t.right, [1, 0, 0]);
    close(back("bottom"), [0, 0, -1]);
  });

  it("iso sits on (+1,-1,+1)", () => {
    const s = 1 / Math.sqrt(3);
    close(back("iso"), [s, -s, s]);
  });

  it("every basis is right-handed and orthonormal; Z is up in side views", () => {
    for (const v of Object.keys(STANDARD_VIEWS) as (keyof typeof STANDARD_VIEWS)[]) {
      const b = viewBasis(STANDARD_VIEWS[v].az, STANDARD_VIEWS[v].el);
      close(cross(b.right, b.up), b.back);
      expect(Math.hypot(...b.up)).toBeCloseTo(1, 12);
    }
    close(viewBasis(0.7, 0).up, [0, 0, 1]);
  });

  it("anglesFromDirection inverts viewBasis", () => {
    for (const [az, el] of [[0.3, 0.2], [-2.5, -1.1], [Math.PI / 4, 0.6155]]) {
      const a = anglesFromDirection(viewBasis(az, el).back);
      expect(a.az).toBeCloseTo(az, 10);
      expect(a.el).toBeCloseTo(el, 10);
    }
    expect(anglesFromDirection([0, 0, 5], 1.25)).toEqual({ az: 1.25, el: Math.PI / 2 });
  });

  it("lerpAngle takes the short way round", () => {
    expect(lerpAngle(3, -3, 0.5)).toBeCloseTo(Math.PI, 10);
    expect(lerpAngle(0.1, -0.1, 1)).toBeCloseTo(-0.1, 12);
  });
});

describe("camera fit", () => {
  const vfov = (30 * Math.PI) / 180;
  const box = boxCorners([-10, -20, -5, 30, 20, 15]);

  it("centres on the bbox and keeps every corner inside the perspective frustum", () => {
    for (const v of Object.keys(STANDARD_VIEWS) as (keyof typeof STANDARD_VIEWS)[]) {
      const b = viewBasis(STANDARD_VIEWS[v].az, STANDARD_VIEWS[v].el);
      for (const aspect of [0.6, 1, 1.8]) {
        const f = fitPoints(box, b, vfov, aspect, 1.1, false);
        expect(f).not.toBeNull();
        if (!f) continue;
        close(f.center, [10, 0, 5]);
        const tanV = Math.tan(vfov / 2);
        let tight = 0;
        for (const p of box) {
          const q = [p[0] - f.center[0], p[1] - f.center[1], p[2] - f.center[2]];
          const x = q[0] * b.right[0] + q[1] * b.right[1] + q[2] * b.right[2];
          const y = q[0] * b.up[0] + q[1] * b.up[1] + q[2] * b.up[2];
          const z = q[0] * b.back[0] + q[1] * b.back[1] + q[2] * b.back[2];
          const depth = f.distance - z;
          expect(depth).toBeGreaterThan(0);
          const nx = Math.abs(x) / (depth * tanV * aspect);
          const ny = Math.abs(y) / (depth * tanV);
          expect(nx).toBeLessThanOrEqual(1 / 1.1 + 1e-9);
          expect(ny).toBeLessThanOrEqual(1 / 1.1 + 1e-9);
          tight = Math.max(tight, nx, ny);
        }
        expect(tight).toBeGreaterThan(1 / 1.1 - 1e-9); // the fit is tight on the limiting corner
      }
    }
  });

  it("keeps every point inside the usable area below a top inset, both projections, landscape and tall", () => {
    // an asymmetric, rotated point cloud (like a door posed open)
    const R = rotation([0, 0, 0], [0, 0, 1], 105);
    const door = boxCorners([0, -2, 0, 60, 2, 80]).map((p): V3 => [
      R[0] * p[0] + R[1] * p[1] + R[2] * p[2] + R[3],
      R[4] * p[0] + R[5] * p[1] + R[6] * p[2] + R[7],
      R[8] * p[0] + R[9] * p[1] + R[10] * p[2] + R[11],
    ]);
    for (const pts of [box, door])
      for (const ortho of [false, true])
        for (const aspect of [1022 / 520, 0.55, 1])
          for (const f of [0, 48 / 520, 0.2])
            for (const v of ["iso", "front", "top", "right"] as const) {
              const b = viewBasis(STANDARD_VIEWS[v].az, STANDARD_VIEWS[v].el);
              const fit = fitPoints(pts, b, vfov, aspect, 1.15, ortho, f)!;
              const tanV = Math.tan(vfov / 2);
              let top = -Infinity, bottom = Infinity, side = 0;
              for (const p of pts) {
                const q = [p[0] - fit.center[0], p[1] - fit.center[1], p[2] - fit.center[2]];
                const x = q[0] * b.right[0] + q[1] * b.right[1] + q[2] * b.right[2];
                const y = q[0] * b.up[0] + q[1] * b.up[1] + q[2] * b.up[2];
                const z = q[0] * b.back[0] + q[1] * b.back[1] + q[2] * b.back[2];
                const w = ortho ? fit.distance * tanV : (fit.distance - z) * tanV; // half height at that depth
                expect(w).toBeGreaterThan(0);
                top = Math.max(top, y / w);
                bottom = Math.min(bottom, y / w);
                side = Math.max(side, Math.abs(x) / (w * aspect));
              }
              expect(top).toBeLessThanOrEqual(1 - 2 * f + 1e-9); // never under the inset
              expect(bottom).toBeGreaterThanOrEqual(-1 - 1e-9);
              expect(side).toBeLessThanOrEqual(1 + 1e-9);
              if (ortho) expect((top + bottom) / 2).toBeCloseTo(-f, 6); // centred in the usable area
            }
  });

  it("orthographic fit frames the projected extent", () => {
    const b = viewBasis(STANDARD_VIEWS.front.az, STANDARD_VIEWS.front.el);
    const f = fitPoints(box, b, vfov, 2, 1, true);
    expect(f).not.toBeNull();
    // front: x extent 40 (half 20), z extent 20 (half 10); aspect 2 -> half height max(10, 20/2) = 10
    expect(viewHeightForDistance(f!.distance, vfov)).toBeCloseTo(20, 10);
  });

  it("perspective and orthographic share one framing: view height <-> distance", () => {
    const d = 123.4;
    expect(distanceForViewHeight(viewHeightForDistance(d, vfov), vfov)).toBeCloseTo(d, 10);
  });

  it("zoomAbout keeps the pivot on its screen ray", () => {
    const target: V3 = [0, 0, 0];
    const pivot: V3 = [10, 5, 0];
    const back: V3 = [0, 0, 1];
    const d = 100;
    const eye = (t: readonly number[], dist: number): V3 => [t[0] + back[0] * dist, t[1] + back[1] * dist, t[2] + back[2] * dist];
    const z = zoomAbout(target, d, pivot, 0.5);
    expect(z.distance).toBe(50);
    const e0 = eye(target, d);
    const e1 = eye(z.target, z.distance);
    const dir0 = new Vector3(...pivot).sub(new Vector3(...e0)).normalize();
    const dir1 = new Vector3(...pivot).sub(new Vector3(...e1)).normalize();
    close([dir0.x, dir0.y, dir0.z], [dir1.x, dir1.y, dir1.z]);
  });
});

describe("pose conversion (row-major Mat4 -> three.js)", () => {
  it("puts the translation column where three.js expects it", () => {
    const m = mat4ToThree(translation([0, 0, 1], 7));
    expect(m.elements[12]).toBe(0);
    expect(m.elements[14]).toBe(7);
    const p = new Vector3(1, 2, 3).applyMatrix4(m);
    close([p.x, p.y, p.z], [1, 2, 10]);
  });

  it("matches poses.apply for a rotation about an off-origin axis", () => {
    const R = rotation([125, -2, 0], [0, 0, 1], 17.205734);
    const p = new Vector3(126, -2, 5).applyMatrix4(mat4ToThree(R));
    const want = [R[0] * 126 + R[1] * -2 + R[2] * 5 + R[3], R[4] * 126 + R[5] * -2 + R[6] * 5 + R[7], R[8] * 126 + R[9] * -2 + R[10] * 5 + R[11]];
    close([p.x, p.y, p.z], want, 9);
    // rotateAbout (motion glyph arc) agrees with the pose
    close(rotateAbout([126, -2, 5], [125, -2, 0], [0, 0, 1], (17.205734 * Math.PI) / 180), want, 9);
  });

  it("falls back to identity on malformed input", () => {
    expect(mat4ToThree([1, 2, 3]).equals(new Matrix4())).toBe(true);
    expect(mat4ToThree(null).equals(new Matrix4())).toBe(true);
    expect(mat4ToThree([NaN, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]).equals(new Matrix4())).toBe(true);
  });
});

describe("section plane", () => {
  it("cuts away the half-space the normal points into; flip keeps it", () => {
    const keepLow = clipPlaneCoefficients([0, 0, 2], 10, false); // plane z = 5 (normal not unit)
    expect(isClipped([0, 0, 6], keepLow)).toBe(true);
    expect(isClipped([0, 0, 4], keepLow)).toBe(false);
    const keepHigh = clipPlaneCoefficients([0, 0, 2], 10, true);
    expect(isClipped([0, 0, 6], keepHigh)).toBe(false);
    expect(isClipped([0, 0, 4], keepHigh)).toBe(true);
  });
});

describe("formatting", () => {
  it("3 decimals, 6 below 0.01 mm, real minus sign", () => {
    expect(formatMm(12.3456789)).toBe("12.346 mm");
    expect(formatMm(0.0012346)).toBe("0.001235 mm");
    expect(formatMm(-1e-9)).toBe("0.000000 mm");
    expect(formatMm(0)).toBe("0.000000 mm");
    expect(formatMm(-0.2)).toBe("−0.200 mm");
  });
});
