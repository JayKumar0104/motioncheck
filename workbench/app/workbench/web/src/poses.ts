/**
 * Rigid poses, the frontend twin of workbench/server/poses.py (phase11/SPEC.md 3.3, 3.4). Lead-owned.
 * Mat4 is row-major, mm. translation: by unit(direction) * t. rotation: right-hand, about the axis through point.
 * The viewer converts with toThreeMatrix (three.js Matrix4.set takes row-major arguments).
 */
import type { Mat4, Motion, Vec3 } from "./contract";
import { IDENTITY } from "./contract";

function unit(v: number[]): Vec3 {
  const n = Math.hypot(v[0], v[1], v[2]);
  if (!(n > 0) || !Number.isFinite(n)) throw new Error(`not a direction: ${v}`);
  return [v[0] / n, v[1] / n, v[2] / n];
}

export function translation(direction: number[], t: number): Mat4 {
  const d = unit(direction);
  return [1, 0, 0, d[0] * t, 0, 1, 0, d[1] * t, 0, 0, 1, d[2] * t, 0, 0, 0, 1];
}

export function rotation(point: number[], axis: number[], angleDeg: number): Mat4 {
  const [x, y, z] = unit(axis);
  const th = (angleDeg * Math.PI) / 180;
  const c = Math.cos(th);
  const s = Math.sin(th);
  const C = 1 - c;
  const r = [
    [c + x * x * C, x * y * C - z * s, x * z * C + y * s],
    [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
    [z * x * C - y * s, z * y * C + x * s, c + z * z * C],
  ];
  const p = point;
  const t = [0, 1, 2].map((i) => p[i] - (r[i][0] * p[0] + r[i][1] * p[1] + r[i][2] * p[2]));
  return [r[0][0], r[0][1], r[0][2], t[0], r[1][0], r[1][1], r[1][2], t[1], r[2][0], r[2][1], r[2][2], t[2], 0, 0, 0, 1];
}

export function compose(a: Mat4, b: Mat4): Mat4 {
  const out = new Array(16).fill(0);
  for (let i = 0; i < 4; i++)
    for (let j = 0; j < 4; j++) {
      let s = 0;
      for (let k = 0; k < 4; k++) s += a[i * 4 + k] * b[k * 4 + j];
      out[i * 4 + j] = s;
    }
  return out;
}

export function apply(m: Mat4, p: number[]): Vec3 {
  return [
    m[0] * p[0] + m[1] * p[1] + m[2] * p[2] + m[3],
    m[4] * p[0] + m[5] * p[1] + m[6] * p[2] + m[7],
    m[8] * p[0] + m[9] * p[1] + m[10] * p[2] + m[11],
  ];
}

/** Pose of the moving solids of `motion` at parameter value (mm or deg). */
export function motionPose(motion: Motion, value: number): Mat4 {
  if (motion.kind === "translation" && motion.translation) return translation(motion.translation.direction, value);
  if (motion.kind === "rotation" && motion.rotation)
    return rotation(motion.rotation.axis_point_mm, motion.rotation.axis_direction, value);
  throw new Error(`motion ${motion.id}: no ${motion.kind} spec`);
}

/**
 * Every solid's absolute pose for `motion` at `value`, in the motion's evaluation state: solids posed by the state
 * (e.g. a door held open at 105 deg) keep their state pose; the moving solids get the motion pose composed after
 * their state pose.
 */
export function scenePoses(motion: Motion | null, value: number | null): Record<string, Mat4> {
  const out: Record<string, Mat4> = {};
  if (!motion) return out;
  for (const p of motion.state?.posed ?? []) for (const k of p.solids) out[k] = p.mat4;
  // A moving solid's non-motion pose is base_poses[key] when the JSON states one (it already includes any state
  // rotation of that solid), else its state pose, else the CAD pose (workbench/server/evidence.py docstring).
  for (const [k, m] of Object.entries(motion.base_poses ?? {})) out[k] = m;
  if (value !== null && Number.isFinite(value)) {
    const m = motionPose(motion, value);
    for (const k of motion.moving) out[k] = compose(m, out[k] ?? IDENTITY);
  }
  return out;
}

export function isIdentity(m: Mat4, tol = 1e-12): boolean {
  return m.every((v, i) => Math.abs(v - IDENTITY[i]) <= tol);
}
