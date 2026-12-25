/**
 * Motion playback arithmetic (pure; tested in playback.test.ts). The animated pose is visual only (SPEC 0.4).
 */
import { niceStep } from "../ui/lib/ticks";

export interface ParamRange {
  min: number;
  max: number;
}

export const SPEEDS = [0.25, 0.5, 1, 2, 4] as const;

/** Seconds for a full stroke at 1x. */
export const STROKE_SECONDS = 4;

export function clampValue(v: number, p: ParamRange): number {
  if (!Number.isFinite(v)) return p.min;
  return Math.min(p.max, Math.max(p.min, v));
}

/** Keyboard / button step: a nice number near 1/100 of the stroke. */
export function stepSize(p: ParamRange): number {
  const span = Math.abs(p.max - p.min);
  if (!(span > 0)) return 0;
  return niceStep(span / 100);
}

/** Step by `dir` steps (Shift: x10). Without loop it clamps; with loop it wraps around the ends. */
export function stepValue(value: number, dir: number, p: ParamRange, mult = 1, loop = false): number {
  const st = stepSize(p) * mult;
  if (!(st > 0)) return p.min;
  const eps = 1e-6;
  if (loop) {
    if (dir > 0 && value >= p.max - st * eps) return p.min;
    if (dir < 0 && value <= p.min + st * eps) return p.max;
  }
  // move to the next point of the step grid (anchored at min) in the step direction, so steps land on round values
  const k = (value - p.min) / st;
  const idx = dir > 0 ? Math.floor(k + eps) + 1 : Math.ceil(k - eps) - 1;
  return round12(clampValue(p.min + idx * st, p));
}

function round12(v: number): number {
  return Math.round(v * 1e12) / 1e12;
}

/** Advance playback by dt seconds. Full stroke takes STROKE_SECONDS / speed. Returns the new value and whether it ended. */
export function advance(
  value: number,
  dtSeconds: number,
  speed: number,
  p: ParamRange,
  loop: boolean,
): { value: number; ended: boolean } {
  const span = p.max - p.min;
  if (!(span > 0)) return { value: p.min, ended: true };
  const dt = Math.max(0, Math.min(dtSeconds, 0.25)); // a stalled tab does not jump the whole stroke
  let v = value + (span / STROKE_SECONDS) * speed * dt;
  if (v >= p.max) {
    if (loop) {
      v = p.min + ((v - p.min) % span);
      return { value: v, ended: false };
    }
    return { value: p.max, ended: true };
  }
  return { value: v, ended: false };
}

/** Where play starts: from the start again if the playhead sits at the end. */
export function playStart(value: number, p: ParamRange): number {
  const span = p.max - p.min;
  return value >= p.max - span * 1e-6 ? p.min : clampValue(value, p);
}
