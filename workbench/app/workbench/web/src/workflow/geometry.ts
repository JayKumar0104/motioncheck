import type { Mat4, Motion, Vec3 } from "../contract";
import { point, type Pose } from "./logic";

export interface Witness {
  event_id: string;
  kind: "first" | "limiting";
  member_a: string;
  member_b: string;
  points: [Vec3, Vec3];
  distance_mm: number;
  pose: { s_mm?: number; angle?: number };
  /** the checker's own kind of a first event (e.g. "below minimum clearance", "interference") */
  label?: string;
  /** Phase 17: the recorded distance is above `exact_up_to_mm`, the most the checker measures exactly: an upper bound */
  upper_bound?: boolean;
  /** Phase 17: ... because a second run, with every answer of the checker's kernel proven, has other values or none. */
  searched?: boolean;
  exact_up_to_mm?: number;
}

/** Phase 16 rc2 (review rc1 W5): the title of a witness event, by the checker's own criterion. The checker's first
 * violation is its first pose definitely below the floor minus the band (or an interference); the core's threshold
 * is never transferred to it. */
export function eventTitle(event: { kind?: string; label?: unknown }): string {
  if (event.kind !== "first") return "Limiting case";
  const k = typeof event.label === "string" ? event.label.trim() : "";
  const low = k.toLowerCase();
  if (low.includes("interference")) return "First interference (checker)";
  if (low.startsWith("below minimum clearance"))
    return "First definite violation: below floor − band" + (low.includes("reaching contact") ? ", reaching contact" : "");
  return k ? `First definite violation (checker: ${k})` : "First definite violation (checker)";
}

// Accept complete records only. Never borrow a point, pose or margin from the parent finding.
export function witnesses(input: unknown, motion: Motion | null) {
  if (!Array.isArray(input) || !motion) return [];
  return input.flatMap((w: Witness) => {
    const value = motion.kind === "translation" ? w?.pose?.s_mm : w?.pose?.angle;
    if (
      typeof w?.event_id !== "string" ||
      !w.event_id ||
      !["first", "limiting"].includes(w.kind) ||
      typeof w.member_a !== "string" ||
      typeof w.member_b !== "string" ||
      !w.member_a ||
      !w.member_b ||
      !Array.isArray(w.points) ||
      w.points.length !== 2 ||
      !w.points.every(point) ||
      !Number.isFinite(w.distance_mm) ||
      w.distance_mm < 0 ||
      typeof value !== "number" ||
      !Number.isFinite(value) ||
      value < motion.param.min ||
      value > motion.param.max
    )
      return [];
    return [{ ...w, value, unit: motion.param.unit }];
  });
}

/** Events the checker recorded without points or a distance (e.g. its first definite violation): listed with
 * their pose and pair, never drawn as a dimension (Phase 14, rc6 W4). */
export function incompleteEvents(input: unknown, motion: Motion | null) {
  if (!Array.isArray(input) || !motion) return [];
  const done = new Set(witnesses(input, motion).map((w) => w.event_id));
  return input.flatMap((w: Partial<Witness> & { bracket_mm?: number[]; note?: string }) =>
    typeof w?.event_id === "string" && !done.has(w.event_id) && ["first", "limiting"].includes(String(w.kind))
      ? [{ ...w, value: motion.kind === "translation" ? w?.pose?.s_mm : w?.pose?.angle, unit: motion.param.unit }]
      : [],
  );
}

// Row-major source-to-build transform. Centre X/Y, put the lowest point on Z=0.
export function buildTransform(pose?: Pose): Mat4 | null {
  const frame = pose?.frame,
    low = pose?.low,
    size = pose?.size;
  if (
    !frame ||
    frame.length !== 3 ||
    !frame.every(point) ||
    !point(low) ||
    !point(size) ||
    size.some((v) => v <= 0)
  )
    return null;
  const [a, b, c] = frame;
  const det =
    a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0]);
  if (Math.abs(det - 1) > 1e-6 || frame.some((row) => Math.abs(Math.hypot(...row) - 1) > 1e-6)) return null;
  return [...a, -low[0] - size[0] / 2, ...b, -low[1] - size[1] / 2, ...c, -low[2], 0, 0, 0, 1];
}
