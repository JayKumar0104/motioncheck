/**
 * Pure ray picking against a solid's display mesh (no WebGL). Two levels: the solid's AABB, then one AABB per B-rep
 * face (from the MeshBundle face ranges), then the triangles of the faces whose box the ray enters. Triangle tests are
 * double-sided (a section can expose back faces). Display mesh only: picking names a face, it never measures.
 */
import type { FaceRange } from "../contract";

export interface PickMesh {
  positions: Float32Array;
  indices: Uint32Array;
  /** Per live range: 1-based face_index (-1 = triangles not covered by any face range). */
  faceIndex: Int32Array;
  faceStart: Int32Array;
  faceCount: Int32Array;
  /** 6 floats per range: min xyz, max xyz. */
  faceBox: Float32Array;
  /** Whole-solid box: min xyz, max xyz. */
  box: Float64Array;
  triangles: number;
}

export interface LocalHit {
  t: number;
  face_index: number | null;
  /** Triangle number (index offset / 3). */
  tri: number;
}

export function buildPickMesh(positions: Float32Array, indices: Uint32Array, faces: readonly FaceRange[]): PickMesh {
  let ranges = faces.filter((f) => f.count > 0 && f.start >= 0 && f.start + f.count <= indices.length);
  if (ranges.length === 0 && indices.length >= 3)
    ranges = [{ face_index: -1, start: 0, count: indices.length - (indices.length % 3), surface: "other" }];
  const n = ranges.length;
  const faceIndex = new Int32Array(n);
  const faceStart = new Int32Array(n);
  const faceCount = new Int32Array(n);
  const faceBox = new Float32Array(n * 6);
  const box = new Float64Array([Infinity, Infinity, Infinity, -Infinity, -Infinity, -Infinity]);
  for (let f = 0; f < n; f++) {
    const r = ranges[f];
    faceIndex[f] = r.face_index;
    faceStart[f] = r.start;
    faceCount[f] = r.count - (r.count % 3);
    let x0 = Infinity, y0 = Infinity, z0 = Infinity, x1 = -Infinity, y1 = -Infinity, z1 = -Infinity;
    const end = r.start + faceCount[f];
    for (let i = r.start; i < end; i++) {
      const v = indices[i] * 3;
      const x = positions[v], y = positions[v + 1], z = positions[v + 2];
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      if (y > y1) y1 = y;
      if (z < z0) z0 = z;
      if (z > z1) z1 = z;
    }
    const o = f * 6;
    faceBox[o] = x0;
    faceBox[o + 1] = y0;
    faceBox[o + 2] = z0;
    faceBox[o + 3] = x1;
    faceBox[o + 4] = y1;
    faceBox[o + 5] = z1;
    if (x0 < box[0]) box[0] = x0;
    if (y0 < box[1]) box[1] = y0;
    if (z0 < box[2]) box[2] = z0;
    if (x1 > box[3]) box[3] = x1;
    if (y1 > box[4]) box[4] = y1;
    if (z1 > box[5]) box[5] = z1;
  }
  return { positions, indices, faceIndex, faceStart, faceCount, faceBox, box, triangles: Math.floor(indices.length / 3) };
}

/**
 * Slab test. Returns the entry distance (>= 0; 0 when the origin is inside) or Infinity when the ray misses the box
 * within [0, tMax]. `inv` is 1/dir per component (Infinity for 0); `pad` inflates the box against float slop.
 */
export function rayBox(
  ox: number, oy: number, oz: number,
  ix: number, iy: number, iz: number,
  b: ArrayLike<number>, o: number, tMax: number, pad: number,
): number {
  let tmin = 0;
  let tmax = tMax;
  // x
  let lo = b[o] - pad, hi = b[o + 3] + pad;
  if (ix === Infinity || ix === -Infinity) {
    if (ox < lo || ox > hi) return Infinity;
  } else {
    let t1 = (lo - ox) * ix, t2 = (hi - ox) * ix;
    if (t1 > t2) { const s = t1; t1 = t2; t2 = s; }
    if (t1 > tmin) tmin = t1;
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return Infinity;
  }
  // y
  lo = b[o + 1] - pad; hi = b[o + 4] + pad;
  if (iy === Infinity || iy === -Infinity) {
    if (oy < lo || oy > hi) return Infinity;
  } else {
    let t1 = (lo - oy) * iy, t2 = (hi - oy) * iy;
    if (t1 > t2) { const s = t1; t1 = t2; t2 = s; }
    if (t1 > tmin) tmin = t1;
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return Infinity;
  }
  // z
  lo = b[o + 2] - pad; hi = b[o + 5] + pad;
  if (iz === Infinity || iz === -Infinity) {
    if (oz < lo || oz > hi) return Infinity;
  } else {
    let t1 = (lo - oz) * iz, t2 = (hi - oz) * iz;
    if (t1 > t2) { const s = t1; t1 = t2; t2 = s; }
    if (t1 > tmin) tmin = t1;
    if (t2 < tmax) tmax = t2;
    if (tmin > tmax) return Infinity;
  }
  return tmin;
}

/** Double-sided Moller-Trumbore. Returns t > 0 or -1. */
export function rayTriangle(
  ox: number, oy: number, oz: number,
  dx: number, dy: number, dz: number,
  ax: number, ay: number, az: number,
  bx: number, by: number, bz: number,
  cx: number, cy: number, cz: number,
): number {
  const e1x = bx - ax, e1y = by - ay, e1z = bz - az;
  const e2x = cx - ax, e2y = cy - ay, e2z = cz - az;
  const px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x;
  const det = e1x * px + e1y * py + e1z * pz;
  if (det > -1e-14 && det < 1e-14) return -1;
  const inv = 1 / det;
  const tx = ox - ax, ty = oy - ay, tz = oz - az;
  const u = (tx * px + ty * py + tz * pz) * inv;
  if (u < -1e-7 || u > 1 + 1e-7) return -1;
  const qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x;
  const v = (dx * qx + dy * qy + dz * qz) * inv;
  if (v < -1e-7 || u + v > 1 + 1e-7) return -1;
  const t = (e2x * qx + e2y * qy + e2z * qz) * inv;
  return t > 0 ? t : -1;
}

/**
 * Nearest hit along the ray (local frame; `dir` need not be unit, t is in units of |dir|) for which `accept(t)` is true
 * (used to skip hits in the half-space a section plane cuts away). Returns null on a miss.
 */
export function raycastPickMesh(
  pm: PickMesh,
  origin: readonly number[],
  dir: readonly number[],
  tMax = Infinity,
  accept?: (t: number) => boolean,
): LocalHit | null {
  const [ox, oy, oz] = origin;
  const [dx, dy, dz] = dir;
  const ix = 1 / dx, iy = 1 / dy, iz = 1 / dz;
  const ext = Math.max(pm.box[3] - pm.box[0], pm.box[4] - pm.box[1], pm.box[5] - pm.box[2], 1e-9);
  const pad = ext * 1e-6;
  if (rayBox(ox, oy, oz, ix, iy, iz, pm.box, 0, tMax, pad) === Infinity) return null;
  const P = pm.positions;
  const I = pm.indices;
  let best = tMax;
  let bestFace = -2;
  let bestTri = -1;
  const n = pm.faceIndex.length;
  for (let f = 0; f < n; f++) {
    if (rayBox(ox, oy, oz, ix, iy, iz, pm.faceBox, f * 6, best, pad) === Infinity) continue;
    const start = pm.faceStart[f];
    const end = start + pm.faceCount[f];
    for (let i = start; i < end; i += 3) {
      const a = I[i] * 3, b = I[i + 1] * 3, c = I[i + 2] * 3;
      const t = rayTriangle(ox, oy, oz, dx, dy, dz, P[a], P[a + 1], P[a + 2], P[b], P[b + 1], P[b + 2], P[c], P[c + 1], P[c + 2]);
      if (t > 0 && t < best && (!accept || accept(t))) {
        best = t;
        bestFace = pm.faceIndex[f];
        bestTri = i / 3;
      }
    }
  }
  if (bestTri < 0) return null;
  return { t: best, face_index: bestFace > 0 ? bestFace : null, tri: bestTri };
}
