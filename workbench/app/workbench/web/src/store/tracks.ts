/**
 * Motion timeline tracks (SPEC 0.4, DESIGN principle 5). Pure; tested in tracks.test.ts.
 *
 * Three kinds of motion evidence stay distinct:
 * - certified intervals: only what the result JSON states (motion.tracks.certified);
 * - sampled measurements: checker-evaluated poses (motion.tracks.sampled) and user probes, never a proof;
 * - the visual pose: the interpolated playhead.
 */
import type { Interval, IntervalKind, Motion, PoseMark } from "../contract";

export const INTERVAL_LABEL: Record<IntervalKind, string> = {
  proved_clear: "proved clear",
  violation: "verified violation",
  unproved: "unproved",
  contact_window: "contact window",
  interference: "interference",
};

/** What the result JSON states about a stretch, in words: verified only in a file that a run of this Workbench wrote. */
export const intervalLabel = (kind: IntervalKind, foreign = false): string =>
  foreign ? `${INTERVAL_LABEL[kind].replace("verified ", "")}, as recorded` : INTERVAL_LABEL[kind];

export const INTERVAL_EXPLAIN: Record<IntervalKind, string> = {
  proved_clear: "The result JSON states this stretch is proved clear of the floor.",
  violation: "The result JSON states a verified violation over this stretch.",
  unproved: "The result JSON states this stretch is neither proved clear nor a verified violation.",
  contact_window: "The result JSON states a declared contact window here (bearing contact allowed).",
  interference: "The result JSON states an interference (solids overlap) over this stretch.",
};

/** Draw order: later kinds paint over earlier ones where intervals overlap. */
const PAINT_ORDER: IntervalKind[] = ["proved_clear", "contact_window", "unproved", "violation", "interference"];

export interface TrackSegment {
  kind: IntervalKind;
  /** Fractions of the [min, max] domain, clipped to [0, 1]. */
  x0: number;
  x1: number;
  /** A point-like interval (lo == hi) drawn as a thin tick. */
  point: boolean;
  interval: Interval;
}

/** Clip and sort certified intervals into drawable segments over [min, max]. Intervals outside are dropped. */
export function trackSegments(intervals: Interval[], min: number, max: number): TrackSegment[] {
  const span = max - min;
  if (!(span > 0)) return [];
  const out: TrackSegment[] = [];
  for (const iv of intervals) {
    let lo = Math.min(iv.lo, iv.hi);
    let hi = Math.max(iv.lo, iv.hi);
    if (!Number.isFinite(lo) || !Number.isFinite(hi)) continue;
    if (hi < min || lo > max) continue;
    lo = Math.max(lo, min);
    hi = Math.min(hi, max);
    out.push({
      kind: iv.kind,
      x0: (lo - min) / span,
      x1: (hi - min) / span,
      point: hi - lo <= span * 1e-9,
      interval: iv,
    });
  }
  out.sort((a, b) => PAINT_ORDER.indexOf(a.kind) - PAINT_ORDER.indexOf(b.kind) || a.x0 - b.x0);
  return out;
}

/** Certified intervals that contain `value` (closed intervals), in paint order. */
export function certifiedAt(intervals: Interval[], value: number): Interval[] {
  return intervals
    .filter((iv) => value >= Math.min(iv.lo, iv.hi) && value <= Math.max(iv.lo, iv.hi))
    .sort((a, b) => PAINT_ORDER.indexOf(b.kind) - PAINT_ORDER.indexOf(a.kind));
}

/** Fraction of the domain covered by each interval kind (union per kind). */
export function coverage(intervals: Interval[], min: number, max: number): Partial<Record<IntervalKind, number>> {
  const span = max - min;
  const out: Partial<Record<IntervalKind, number>> = {};
  if (!(span > 0)) return out;
  const byKind = new Map<IntervalKind, [number, number][]>();
  for (const s of trackSegments(intervals, min, max)) {
    const arr = byKind.get(s.kind) ?? [];
    arr.push([s.x0, s.x1]);
    byKind.set(s.kind, arr);
  }
  for (const [k, arr] of byKind) {
    arr.sort((a, b) => a[0] - b[0]);
    let total = 0;
    let cur: [number, number] | null = null;
    for (const r of arr) {
      if (!cur || r[0] > cur[1]) {
        if (cur) total += cur[1] - cur[0];
        cur = [r[0], r[1]];
      } else cur[1] = Math.max(cur[1], r[1]);
    }
    if (cur) total += cur[1] - cur[0];
    out[k] = total;
  }
  return out;
}

export type MarkKind = "first_failure" | "worst" | "limiting" | "witness";

export interface TimelineMark {
  kind: MarkKind;
  value: number;
  bracket?: [number, number];
  label: string;
  json_path?: string;
  /** (moving, obstacle) the mark belongs to (Phase 17, P2). */
  pair?: string[];
  /** Its stage, scenario, or that its distance is only an upper bound. */
  note?: string;
}

export const MARK_LABEL: Record<MarkKind, string> = {
  first_failure: "first failure",
  worst: "worst evaluated",
  limiting: "limiting",
  witness: "witness pose",
};

/** Markers along the stroke, sorted by value. */
export function timelineMarks(m: Motion): TimelineMark[] {
  const out: TimelineMark[] = [];
  const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
  const about = (mk: PoseMark) => ({
    pair: mk.pair,
    note:
      [
        mk.stage ? `stage ${mk.stage.replace(/_/g, " ")}` : "",
        mk.scenario?.text ?? mk.scope ?? "",
        mk.searched
          ? "its distance is an upper bound: measured again, the parts come closer, or that could not be proven"
          : mk.upper_bound
            ? "its distance is an upper bound: more than the checker measures exactly"
            : "",
      ]
        .filter(Boolean)
        .join("; ") || undefined,
  });
  if (m.first_failure && ok(m.first_failure.value))
    out.push({
      kind: "first_failure",
      value: m.first_failure.value,
      bracket: m.first_failure.bracket,
      label: MARK_LABEL.first_failure,
      json_path: m.first_failure.json_path,
      ...about(m.first_failure),
    });
  if (m.worst && ok(m.worst.value))
    out.push({
      kind: "worst",
      value: m.worst.value,
      label: MARK_LABEL.worst,
      json_path: m.worst.json_path,
      ...about(m.worst),
    });
  if (m.limiting && ok(m.limiting.value))
    out.push({
      kind: "limiting",
      value: m.limiting.value,
      label: MARK_LABEL.limiting,
      json_path: m.limiting.json_path,
      ...about(m.limiting),
    });
  for (const w of m.witness_poses ?? [])
    if (ok(w.value))
      out.push({ kind: "witness", value: w.value, label: `witness ${w.witness_id}`, json_path: w.json_path });
  out.sort((a, b) => a.value - b.value);
  return out;
}

/** The next marker strictly after (dir 1) or before (dir -1) `value`, or null. */
export function adjacentMark(marks: TimelineMark[], value: number, dir: 1 | -1, eps = 1e-9): TimelineMark | null {
  if (dir > 0) return marks.find((mk) => mk.value > value + eps) ?? null;
  for (let i = marks.length - 1; i >= 0; i--) if (marks[i].value < value - eps) return marks[i];
  return null;
}

// ------------------------------------------------------------------------------------------------ rows (ruling P11-E2)

/** Optional interval fields (adapter P11-E2): stage scope and conditional PASS. Read defensively. */
export function intervalStage(iv: Interval): string | null {
  const x = iv as Interval & { stage?: unknown };
  if (typeof iv.scope === "string" && iv.scope.startsWith("stage")) {
    if (typeof x.stage === "string" && x.stage) return x.stage;
    const rest = iv.scope.replace(/^stage[\s:]*/, "").trim();
    return rest || "stage";
  }
  return typeof x.stage === "string" && x.stage ? x.stage : null;
}

/** Pairs an interval is stated for: key pairs, or (when the JSON gives prose) one-element entries. */
export function intervalPairs(iv: Interval): string[][] {
  const x = iv as Interval & { pairs?: unknown };
  if (Array.isArray(x.pairs) && x.pairs.length)
    return x.pairs
      .map((p) => (Array.isArray(p) ? p.map(String) : typeof p === "string" ? [p] : null))
      .filter((p): p is string[] => !!p && p.length > 0);
  return iv.pair?.length ? [iv.pair] : [];
}

export function isConditional(x: object | null | undefined): boolean {
  return !!x && (x as { conditional?: unknown }).conditional === true;
}

export interface CertRow {
  /** null = the operation row. */
  stage: string | null;
  pairs: string[][];
  intervals: Interval[];
}

/**
 * Split certified intervals into the operation row and one row per stage (ruling P11-E2):
 * - proved_clear is on the operation row only when its scope is "operation"; a stage-scoped proved_clear goes only on
 *   its stage row (proved for that stage's pairs only); a proved_clear with no stated scope goes on its own
 *   "scope not stated" row, never on the operation row;
 * - violation, interference, unproved and contact intervals are evidence against the operation: they go on the
 *   operation row, and also on their stage row when they carry a stage.
 */
export const UNSCOPED = "(scope not stated)";

export function certifiedRows(intervals: Interval[]): CertRow[] {
  const op: CertRow = { stage: null, pairs: [], intervals: [] };
  const stages = new Map<string, CertRow>();
  const addTo = (name: string, iv: Interval) => {
    let row = stages.get(name);
    if (!row) {
      row = { stage: name, pairs: [], intervals: [] };
      stages.set(name, row);
    }
    row.intervals.push(iv);
    for (const p of intervalPairs(iv)) if (!row.pairs.some((q) => q.join("|") === p.join("|"))) row.pairs.push(p);
  };
  for (const iv of intervals) {
    const st = intervalStage(iv);
    if (iv.kind !== "proved_clear") {
      op.intervals.push(iv);
      if (st) addTo(st, iv);
    } else if (iv.scope === "operation") op.intervals.push(iv);
    else addTo(st ?? UNSCOPED, iv);
  }
  return [op, ...stages.values()];
}
