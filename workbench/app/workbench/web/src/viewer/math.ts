/**
 * Pure viewer math (no DOM, no WebGL): face lookup, standard views, camera fit, zoom, section plane, formatting.
 *
 * World frame: the assembly frame, Z up, millimetres. A view is (azimuth, elevation) about the orbit target:
 *   back(az, el)  = (cos el sin az, -cos el cos az, sin el)   direction from the target to the camera
 *   right(az)     = (cos az, sin az, 0)
 *   up(az, el)    = back x right = (-sin el sin az, sin el cos az, cos el)
 * az = 0, el = 0 is the front view: the camera sits on -Y and looks along +Y, X to the right, Z up.
 */
import { Matrix4 } from "three";
import type { FaceRange, Mat4, StandardView } from "../contract";

export type V3 = [number, number, number];

// ------------------------------------------------------------------------------------------- face lookup
/** Face ranges sorted by start (count > 0 only), for triangle -> face_index lookup by binary search. */
export interface FaceLookup {
  start: Int32Array;
  end: Int32Array;
  face: Int32Array;
}

export function buildFaceLookup(faces: readonly FaceRange[]): FaceLookup {
  const live = faces.filter((f) => f.count > 0).sort((a, b) => a.start - b.start);
  const start = new Int32Array(live.length);
  const end = new Int32Array(live.length);
  const face = new Int32Array(live.length);
  live.forEach((f, i) => {
    start[i] = f.start;
    end[i] = f.start + f.count;
    face[i] = f.face_index;
  });
  return { start, end, face };
}

/** 1-based face_index of triangle `tri` (index offset 3*tri), or null when no face range covers it. */
export function faceIndexForTriangle(lk: FaceLookup, tri: number): number | null {
  const idx = tri * 3;
  let lo = 0;
  let hi = lk.start.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (lk.start[mid] <= idx) lo = mid + 1;
    else hi = mid - 1;
  }
  if (hi < 0) return null;
  return idx < lk.end[hi] ? lk.face[hi] : null;
}

// ------------------------------------------------------------------------------------------- views
export interface ViewAngles {
  /** radians */
  az: number;
  /** radians, clamped to [-pi/2, pi/2] */
  el: number;
}

const ISO_EL = Math.atan(1 / Math.SQRT2); // camera on (+1,-1,+1): elevation 35.264 deg

/**
 * CAD convention, Z up. front: camera on -Y looking +Y; back: on +Y looking -Y; right: on +X looking -X; left: on -X
 * looking +X; top: on +Z looking -Z with +Y up on screen; bottom: on -Z looking +Z with -Y up; iso: camera on
 * (+1,-1,+1) looking at the target (X to the lower right, Y to the upper right, Z up).
 */
export const STANDARD_VIEWS: Record<StandardView, ViewAngles> = {
  front: { az: 0, el: 0 },
  back: { az: Math.PI, el: 0 },
  right: { az: Math.PI / 2, el: 0 },
  left: { az: -Math.PI / 2, el: 0 },
  top: { az: 0, el: Math.PI / 2 },
  bottom: { az: 0, el: -Math.PI / 2 },
  iso: { az: Math.PI / 4, el: ISO_EL },
};

export interface Basis {
  right: V3;
  up: V3;
  back: V3;
}

export function viewBasis(az: number, el: number): Basis {
  const ca = Math.cos(az);
  const sa = Math.sin(az);
  const ce = Math.cos(el);
  const se = Math.sin(el);
  return {
    right: [ca, sa, 0],
    up: [-se * sa, se * ca, ce],
    back: [ce * sa, -ce * ca, se],
  };
}

/** Angles whose back vector points along `dir` (target -> camera). `fallbackAz` is kept when looking straight down/up. */
export function anglesFromDirection(dir: readonly number[], fallbackAz = 0): ViewAngles {
  const n = Math.hypot(dir[0], dir[1], dir[2]);
  if (!(n > 0)) return { az: fallbackAz, el: 0 };
  const z = Math.max(-1, Math.min(1, dir[2] / n));
  const el = Math.asin(z);
  const horiz = Math.hypot(dir[0], dir[1]) / n;
  const az = horiz < 1e-9 ? fallbackAz : Math.atan2(dir[0], -dir[1]);
  return { az, el };
}

/** Wrap to (-pi, pi]. */
export function wrapAngle(a: number): number {
  let r = a % (2 * Math.PI);
  if (r <= -Math.PI) r += 2 * Math.PI;
  else if (r > Math.PI) r -= 2 * Math.PI;
  return r;
}

export function lerpAngle(a: number, b: number, t: number): number {
  return a + wrapAngle(b - a) * t;
}

export function easeInOutCubic(t: number): number {
  const x = Math.max(0, Math.min(1, t));
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}

// ------------------------------------------------------------------------------------------- camera fit
export function viewHeightForDistance(distance: number, vfovRad: number): number {
  return 2 * distance * Math.tan(vfovRad / 2);
}

export function distanceForViewHeight(height: number, vfovRad: number): number {
  return height / (2 * Math.tan(vfovRad / 2));
}

export function mmPerPx(viewHeightMm: number, viewportHeightPx: number): number {
  return viewportHeightPx > 0 ? viewHeightMm / viewportHeightPx : 0;
}

export interface FitResult {
  center: V3;
  /** Orbit distance. In orthographic mode the visible height is viewHeightForDistance(distance, vfov). */
  distance: number;
}

/**
 * Frame `points` (world mm) for a camera with basis `b`: the distance is the smallest that keeps every point inside the
 * frustum with `margin` (>= 1) of breathing room, and the points' bbox centre sits in the middle of the usable area.
 *
 * `insetTop` (fraction f of the viewport height, e.g. 48 px under a floating toolbar) is unusable: the usable area is
 * NDC y in [-1, 1 - 2f], centred on NDC y = -f, so the target is raised by f * d * tanV above the bbox centre (the
 * centre then projects to NDC -f) and the vertical room shrinks by (1 - f). For a point at camera-space (x, y, z)
 * relative to the bbox centre:
 *   perspective   d >= z + margin*|x|/tanH   and   d >= z + margin*|y/tanV - f*z| / (1 - f)
 *   orthographic  half height >= margin*|y| / (1 - f)   and   >= margin*|x| / aspect      (d = half height / tanV)
 * With f = 0 these are the symmetric conditions.
 */
export function fitPoints(
  points: readonly V3[],
  b: Basis,
  vfovRad: number,
  aspect: number,
  margin: number,
  orthographic: boolean,
  insetTop = 0,
): FitResult | null {
  if (points.length === 0) return null;
  const lo: V3 = [Infinity, Infinity, Infinity];
  const hi: V3 = [-Infinity, -Infinity, -Infinity];
  for (const p of points)
    for (let i = 0; i < 3; i++) {
      lo[i] = Math.min(lo[i], p[i]);
      hi[i] = Math.max(hi[i], p[i]);
    }
  // centre on the middle of the projected extent (not the world AABB centre: posed / rotated solids project unevenly)
  const c0: V3 = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  for (const p of points) {
    const q = [p[0] - c0[0], p[1] - c0[1], p[2] - c0[2]];
    const x = q[0] * b.right[0] + q[1] * b.right[1] + q[2] * b.right[2];
    const y = q[0] * b.up[0] + q[1] * b.up[1] + q[2] * b.up[2];
    const z = q[0] * b.back[0] + q[1] * b.back[1] + q[2] * b.back[2];
    x0 = Math.min(x0, x); x1 = Math.max(x1, x);
    y0 = Math.min(y0, y); y1 = Math.max(y1, y);
    z0 = Math.min(z0, z); z1 = Math.max(z1, z);
  }
  const mx = (x0 + x1) / 2, my = (y0 + y1) / 2, mz = (z0 + z1) / 2;
  const c: V3 = [
    c0[0] + b.right[0] * mx + b.up[0] * my + b.back[0] * mz,
    c0[1] + b.right[1] * mx + b.up[1] * my + b.back[1] * mz,
    c0[2] + b.right[2] * mx + b.up[2] * my + b.back[2] * mz,
  ];
  const f = Math.max(0, Math.min(0.4, insetTop));
  const room = 1 - f;
  const tanV = Math.tan(vfovRad / 2);
  const asp = aspect > 0 ? aspect : 1;
  const tanH = tanV * asp;
  let d = 0;
  let half = 0;
  let zmax = -Infinity;
  for (const p of points) {
    const q = [p[0] - c[0], p[1] - c[1], p[2] - c[2]];
    const x = q[0] * b.right[0] + q[1] * b.right[1] + q[2] * b.right[2];
    const y = q[0] * b.up[0] + q[1] * b.up[1] + q[2] * b.up[2];
    const z = q[0] * b.back[0] + q[1] * b.back[1] + q[2] * b.back[2];
    zmax = Math.max(zmax, z);
    d = Math.max(d, z + (margin * Math.abs(x)) / tanH, z + (margin * Math.abs(y / tanV - f * z)) / room);
    half = Math.max(half, (margin * Math.abs(y)) / room, (margin * Math.abs(x)) / asp);
  }
  let distance = orthographic ? half / tanV : d;
  const extent = Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]);
  const floor = Math.max(extent * 0.05, 1e-3);
  if (!orthographic) distance = Math.max(distance, zmax + floor);
  if (!(distance > floor)) distance = Math.max(floor, extent);
  // raise the target so the centre lands in the middle of the usable area (NDC y = -f)
  const s = f * distance * tanV;
  return { center: [c[0] + b.up[0] * s, c[1] + b.up[1] * s, c[2] + b.up[2] * s], distance };
}

/** The 8 corners of an axis-aligned box [xmin,ymin,zmin,xmax,ymax,zmax]. */
export function boxCorners(b: readonly number[]): V3[] {
  const out: V3[] = [];
  for (let i = 0; i < 8; i++) out.push([i & 1 ? b[3] : b[0], i & 2 ? b[4] : b[1], i & 4 ? b[5] : b[2]]);
  return out;
}

/** Distance that fits a sphere of `radius` in a perspective frustum (with margin), or its ortho equivalent. */
export function distanceForSphere(radius: number, vfovRad: number, aspect: number, margin: number): number {
  const half = Math.min(vfovRad / 2, Math.atan(Math.tan(vfovRad / 2) * Math.max(aspect, 1e-6)));
  return (radius * margin) / Math.sin(half);
}

/**
 * Zoom about `pivot` by factor s (s < 1 zooms in): the camera and target are scaled about the pivot, so the pivot keeps
 * its screen position and the view direction is unchanged.
 */
export function zoomAbout(target: readonly number[], distance: number, pivot: readonly number[], s: number): { target: V3; distance: number } {
  return {
    target: [pivot[0] + (target[0] - pivot[0]) * s, pivot[1] + (target[1] - pivot[1]) * s, pivot[2] + (target[2] - pivot[2]) * s],
    distance: distance * s,
  };
}

// ------------------------------------------------------------------------------------------- poses
/** Row-major Mat4 (contract) -> three.js Matrix4 (Matrix4.set takes row-major arguments). Invalid input -> identity. */
export function mat4ToThree(m: Mat4 | null | undefined, out: Matrix4 = new Matrix4()): Matrix4 {
  if (!m || m.length !== 16 || !m.every((v) => Number.isFinite(v))) return out.identity();
  return out.set(m[0], m[1], m[2], m[3], m[4], m[5], m[6], m[7], m[8], m[9], m[10], m[11], m[12], m[13], m[14], m[15]);
}

// ------------------------------------------------------------------------------------------- section plane
/**
 * Section convention: the plane is n.x = offset_mm (n normalised). By default the half-space the normal points into
 * (n.x > offset) is cut away, so you look against the normal at the cut; flip keeps that half instead.
 * Returns three.js Plane coefficients (kept where normal.x + constant >= 0).
 */
export function clipPlaneCoefficients(normal: readonly number[], offset: number, flip: boolean): { normal: V3; constant: number } {
  const n = Math.hypot(normal[0], normal[1], normal[2]);
  const u: V3 = n > 0 ? [normal[0] / n, normal[1] / n, normal[2] / n] : [0, 0, 1];
  const off = n > 0 ? offset / n : offset;
  return flip ? { normal: u, constant: -off } : { normal: [-u[0], -u[1], -u[2]], constant: off };
}

export function isClipped(p: readonly number[], plane: { normal: readonly number[]; constant: number }): boolean {
  return p[0] * plane.normal[0] + p[1] * plane.normal[1] + p[2] * plane.normal[2] + plane.constant < 0;
}

// ------------------------------------------------------------------------------------------- formatting
/** "12.345 mm" (3 decimals), or 6 decimals when |v| < 0.01 mm. A real minus sign (U+2212) for negatives. */
export function formatMm(v: number): string {
  if (!Number.isFinite(v)) return "— mm";
  const s = Math.abs(v) < 0.01 ? v.toFixed(6) : v.toFixed(3);
  const signed = /[1-9]/.test(s) ? s : s.replace("-", ""); // never "-0.000000"
  return signed.replace("-", "−") + " mm";
}

// ------------------------------------------------------------------------------------------- small vector helpers
export function sub(a: readonly number[], b: readonly number[]): V3 {
  return [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
}
export function add(a: readonly number[], b: readonly number[]): V3 {
  return [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
}
export function scale(a: readonly number[], s: number): V3 {
  return [a[0] * s, a[1] * s, a[2] * s];
}
export function dot(a: readonly number[], b: readonly number[]): number {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
export function cross(a: readonly number[], b: readonly number[]): V3 {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}
export function norm(a: readonly number[]): number {
  return Math.hypot(a[0], a[1], a[2]);
}
export function normalize(a: readonly number[]): V3 {
  const n = norm(a);
  return n > 0 ? [a[0] / n, a[1] / n, a[2] / n] : [0, 0, 0];
}
/** Any unit vector perpendicular to unit `u`. */
export function perpendicular(u: readonly number[]): V3 {
  const a: V3 = Math.abs(u[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0];
  return normalize(cross(u, a));
}
/** Rotate point p about the axis through `point` along unit `axis` by `rad` (right-hand). */
export function rotateAbout(p: readonly number[], point: readonly number[], axis: readonly number[], rad: number): V3 {
  const v = sub(p, point);
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const kxv = cross(axis, v);
  const kdv = dot(axis, v);
  return [
    point[0] + v[0] * c + kxv[0] * s + axis[0] * kdv * (1 - c),
    point[1] + v[1] * c + kxv[1] * s + axis[1] * kdv * (1 - c),
    point[2] + v[2] * c + kxv[2] * s + axis[2] * kdv * (1 - c),
  ];
}
