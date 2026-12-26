/**
 * Data preparation for the clearance plot (pure; tested in chartData.test.ts). Sampled series stay sampled; the
 * certified envelope stays certified; probes stay probes (SPEC 0.4, 0.5).
 *
 * Phase 17 (contract P): the server decides which pair the result calls limiting (Motion.curve). Nothing here picks a
 * pair: a curve that is not available is reported with its reason, and no other pair is drawn or named in its place. A
 * distance above what the checker measures exactly is an upper bound: it is kept apart and never plotted at its value.
 */
import type { IntervalKind, Motion, ProbeSample, Sample } from "../../contract";
import { certifiedAt, certifiedRows } from "../../store/tracks";
import { noGap } from "../../format";
import { limitAt, limitPieces } from "../../workflow/statement";
import { niceStep } from "../lib/ticks";

export interface Series {
  /** Identity: the row of the checker's pair table, or the pair with its stage and scenario; never the names alone. */
  key: string;
  pair: string[];
  /** Exact distances, by value. */
  points: [number, number][];
  /** Poses whose recorded distance is only an upper bound: the clearance there is more than `limit`. */
  above: [number, number][];
  /** The most the checker measures exactly for this pair, when the result states it. */
  limit: number | null;
  /** What a line may join: neighbouring exact poses of one search. */
  runs: [number, number][][];
  limiting: boolean;
  /** The pair of the first violation. */
  first: boolean;
  stage?: string;
  scenario?: string;
}

export function pairKey(pair: readonly string[] | null | undefined): string {
  return pair && pair.length ? pair.join(" | ") : "";
}

const samePair = (a: readonly string[] | null | undefined, b: readonly string[] | null | undefined) =>
  !!a?.length && pairKey(a) === pairKey(b);

export interface LimitingView {
  /** (moving, obstacle) of the result's limiting record, or null when it names none. */
  pair: string[] | null;
  /** Its row in the checker's pair table. */
  id: string | null;
  stage: string | null;
  /** What the limiting record covers when that is not everything the operation checks: "nominal geometry". */
  scope: string | null;
  envelope: [number, number][] | null;
  /** The most the checker measures exactly for this pair. */
  limit: number | null;
  /** Why no bound is drawn. */
  reason: string | null;
  /** Set when every recorded distance is an upper bound: which pair is closest is not established. */
  unestablished: string | null;
}

/** The limiting pair of the result and its bound, exactly as the document states them. */
export function limitingView(m: Motion): LimitingView {
  const c = m.curve;
  if (c) {
    const drawn = c.available && (c.envelope?.length ?? 0) > 1;
    return {
      pair: c.pair?.length ? c.pair : null,
      id: c.pair_id ?? null,
      stage: c.stage ?? null,
      scope: c.scope ?? null,
      envelope: drawn ? c.envelope! : null,
      limit: c.exact_up_to_mm ?? null,
      reason: drawn ? null : (c.reason?.message ?? "the result states no curve for its limiting pair"),
      unestablished: c.established === false ? (c.message ?? "the closest pair is not established") : null,
    };
  }
  // A document of an older adapter: its marks name the limiting pair. Its one envelope may be the first violation's, so it
  // is drawn only when it is that very pair's; without any mark it is the only pair the document names.
  const marked = [m.limiting?.pair, m.worst?.pair].find((p) => Array.isArray(p) && p.length) ?? null;
  const own = m.tracks.envelope_pair;
  const pair = marked ?? (!m.first_failure && own?.length ? own : null);
  const envelope = samePair(own, pair) && (m.tracks.envelope?.length ?? 0) > 1 ? m.tracks.envelope! : null;
  return {
    pair: pair ? [...pair] : null,
    id: null,
    stage: null,
    scope: null,
    envelope,
    limit: null,
    reason: envelope ? null : "this document states no curve for the result's limiting pair",
    unestablished: null,
  };
}

/** The pair the result calls limiting. */
export function limitingPair(m: Motion): string[] | null {
  return limitingView(m).pair;
}

/** The most the checker measures exactly for a sample's pair: its row, or (older documents) that pair's clip value. */
function exactLimits(m: Motion): (s: Sample) => number | null {
  const byId = new Map((m.pairs ?? []).map((r) => [r.id, r.exact_up_to_mm ?? null]));
  const byPair = new Map<string, number>();
  if (!m.pairs && Array.isArray(m.tracks.envelopes))
    for (const e of m.tracks.envelopes as { pair?: string[]; cap_mm?: number }[])
      if (typeof e?.cap_mm === "number") byPair.set(pairKey(e.pair), e.cap_mm);
  return (s) => (s.pair_id ? (byId.get(s.pair_id) ?? null) : (byPair.get(pairKey(s.pair)) ?? null));
}

/**
 * Checker-evaluated samples, one series per row of the checker's pair table (stage results: per search), by value. The
 * limiting pair comes first, then the pair of the first violation.
 */
export function sampledSeries(m: Motion): Series[] {
  const lim = limitingView(m);
  const ff = m.first_failure;
  const limitOf = exactLimits(m);
  type Row = { p: [number, number]; above: boolean };
  const groups = new Map<string, { s: Sample; limit: number | null; rows: Row[]; searched: boolean }>();
  for (const s of m.tracks.sampled as Sample[]) {
    if (!Number.isFinite(s.value) || !Number.isFinite(s.distance_mm)) continue;
    const k = [s.pair_id ?? pairKey(s.pair), s.stage, s.scenario].filter(Boolean).join(" @ ");
    const limit = limitOf(s);
    const g = groups.get(k) ?? { s, limit, rows: [], searched: true };
    g.rows.push({
      p: [s.value, s.distance_mm],
      above: s.upper_bound === true || (!m.pairs && limit !== null && s.distance_mm > limit + 5e-7),
    });
    // consecutive poses of one search make a profile; the closest points of separate searches do not
    if (s.stage || /(\.closest|\.distance_mm|_pair)$/.test(s.json_path ?? "")) g.searched = false;
    groups.set(k, g);
  }
  const out: Series[] = [];
  for (const [key, g] of groups) {
    g.rows.sort((a, b) => a.p[0] - b.p[0]);
    const { s } = g;
    const isLimiting = s.scenario
      ? false
      : lim.id
        ? s.pair_id === lim.id
        : samePair(s.pair, lim.pair) && (!lim.stage || s.stage === lim.stage);
    const isFirst = !ff
      ? false
      : ff.pair_id
        ? s.pair_id === ff.pair_id
        : samePair(s.pair, ff.pair) && (!ff.stage || s.stage === ff.stage) && (s.scenario ?? null) === (ff.scenario?.text ?? null);
    const runs: [number, number][][] = [];
    let open = false;
    for (const r of g.rows) {
      if (r.above) open = false;
      else if (open && g.searched) runs[runs.length - 1].push(r.p);
      else {
        runs.push([r.p]);
        open = true;
      }
    }
    out.push({
      key,
      pair: s.pair ? [...s.pair] : [],
      points: g.rows.filter((r) => !r.above).map((r) => r.p),
      above: g.rows.filter((r) => r.above).map((r) => r.p),
      limit: g.limit,
      runs,
      limiting: isLimiting,
      first: isFirst,
      stage: s.stage,
      scenario: s.scenario,
    });
  }
  // an older document that names no pair at all and holds one series: there is nothing it could be mistaken for
  if (!m.curve && !lim.pair && out.length === 1) out[0].limiting = true;
  const rank = (s: Series) => (s.limiting ? 0 : s.first ? 1 : 2);
  out.sort((a, b) => rank(a) - rank(b) || b.points.length + b.above.length - a.points.length - a.above.length);
  return out;
}

/**
 * User probe samples as one series per pair. A probe returns only the closest pair at each pose, so a line joins
 * neighbouring poses of one pair and never bridges poses where another pair was closer.
 */
export function probeSeries(samples: ProbeSample[] | undefined): Series[] {
  if (!samples?.length) return [];
  const groups = new Map<string, Series>();
  let last = "";
  for (const s of [...samples].sort((a, b) => a.value - b.value)) {
    if (!Number.isFinite(s.distance_mm)) {
      last = "";
      continue;
    }
    const k = pairKey(s.pair);
    const g = groups.get(k) ?? {
      key: k,
      pair: s.pair ? [...s.pair] : [],
      points: [],
      above: [],
      limit: null,
      runs: [],
      limiting: false,
      first: false,
    };
    const p: [number, number] = [s.value, s.distance_mm];
    g.points.push(p);
    if (last === k && g.runs.length) g.runs[g.runs.length - 1].push(p);
    else g.runs.push([p]);
    last = k;
    groups.set(k, g);
  }
  return [...groups.values()];
}

/** Minimum over pairs at each probed value: the probe's "closest present solid" curve. */
export function probeMinimum(samples: ProbeSample[] | undefined): [number, number][] {
  const best = new Map<number, number>();
  for (const s of samples ?? []) {
    if (!Number.isFinite(s.distance_mm)) continue;
    const cur = best.get(s.value);
    if (cur === undefined || s.distance_mm < cur) best.set(s.value, s.distance_mm);
  }
  return [...best.entries()].sort((a, b) => a[0] - b[0]);
}

export interface Floor { lo: number; hi: number; mm: number }
/** The gap that the tightest pair needs, along the way: one piece where it is the same everywhere, several near a seat. Only from the row of this pair, or from the limiting record itself when
 * that holds for the whole way; the requirement of another pair, stage or margin is no line in this plot (rc4). */
export function motionFloors(m: Motion): Floor[] {
  const { id, pair } = limitingView(m), whole = (mm: number) => [{ lo: m.param.min, hi: m.param.max, mm }];
  const row = m.pairs?.find((r) => (id ? r.id === id : samePair(r.pair, pair)));
  if (!row && m.limits?.length) return limitPieces(m).map((l) => ({ lo: Math.max(l.lo, m.param.min), hi: Math.min(l.hi, m.param.max), mm: l.mm })).filter((l) => l.hi > l.lo);
  if (row?.contact === "end_of_travel") return []; // it is asked to be touched
  if (typeof row?.requirement_mm === "number") return whole(row.requirement_mm);
  const own = m.floor;
  return own && Number.isFinite(own.mm) && !own.stage && (!own.pair?.length || samePair(own.pair, pair)) ? whole(own.mm) : [];
}

export function motionBand(m: Motion): number | null {
  const extra = m as unknown as { band_mm?: unknown };
  return typeof extra.band_mm === "number" && extra.band_mm > 0 ? extra.band_mm : null;
}

export type YMode = "near" | "full";

/** Every y value drawn: exact distances, the level "more than" is drawn at, probes and the certified envelope. */
export function plotValues(
  series: Series[],
  probes: Series[],
  envelope: [number, number][] | null | undefined,
): number[] {
  const ys: number[] = [];
  for (const s of [...series, ...probes]) {
    for (const p of s.points) if (Number.isFinite(p[1])) ys.push(p[1]);
    if (s.above.length && s.limit !== null) ys.push(s.limit);
  }
  for (const p of envelope ?? []) if (Number.isFinite(p[1])) ys.push(p[1]);
  return ys;
}

/**
 * y domain of the clearance plot. Clearance is never negative, so the bottom is 0 unless a plotted value is below 0.
 * "near": the top is max(6 × floor, 1 mm, the first nice tick above the floor), so the floor stands clear of 0; values
 * above it are clipped (drawn as ▲ at the top). "full": the top covers every plotted value. Without a floor, "near"
 * falls back to "full".
 */
export function plotYDomain(values: number[], floor: number | null, mode: YMode): [number, number] {
  const ys = values.filter((v) => Number.isFinite(v));
  const minV = ys.length ? Math.min(...ys) : 0;
  let lo = 0;
  if (minV < 0) {
    const st = niceStep(Math.abs(minV) / 2) || 1;
    lo = Math.floor(minV / st - 1e-9) * st;
  }
  let hi: number;
  if (mode === "near" && floor !== null && floor > 0) {
    const st = niceStep(floor);
    const tickAbove = Math.ceil(floor / st + 1e-9) * st;
    hi = Math.max(6 * floor, 1, tickAbove);
  } else {
    const maxV = Math.max(...ys, floor ?? 0, 0);
    hi = maxV > 0 ? maxV * 1.08 : 1;
  }
  const st = niceStep((hi - lo) / 4) || 1;
  hi = Math.ceil(hi / st - 1e-9) * st;
  return [lo, Number(hi.toFixed(9))];
}

/** Radius of a measured point of the tightest pair, in px. */
export const DOT = 2.4;

/** Width of the bound's line. */
export const BOUND_STROKE = 1.5;

/**
 * The certified bound as an SVG path. Where the line is, the bound is at least as high: the coordinates are not rounded, and
 * the upper edge of the stroke, not its middle, runs along the bound (y grows downwards).
 */
export function boundPath(points: [number, number][], x: (v: number) => number, y: (v: number) => number): string {
  return points.map((p, i) => `${i ? "L" : "M"}${x(p[0])},${y(p[1]) + BOUND_STROKE / 2}`).join("");
}

/** Kept for callers that want the full range over series, probes and envelope. */
export function plotDomain(
  series: Series[],
  probes: Series[],
  envelope: [number, number][] | undefined,
  floor: number | null,
): [number, number] {
  return plotYDomain(plotValues(series, probes, envelope), floor, "full");
}

/** Nearest point (by value) in a sorted series. */
export function nearest(points: [number, number][], v: number): [number, number] | null {
  if (!points.length) return null;
  let lo = 0;
  let hi = points.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (points[mid][0] < v) lo = mid;
    else hi = mid;
  }
  return Math.abs(points[lo][0] - v) <= Math.abs(points[hi][0] - v) ? points[lo] : points[hi];
}

/** The recorded pose of one series nearest to `v`: an exact distance, or only a bound on it. */
export function nearestPose(s: Series, v: number): { value: number; mm: number; above: boolean } | null {
  const e = nearest(s.points, v);
  const a = nearest(s.above, v);
  if (!e && !a) return null;
  if (e && (!a || Math.abs(e[0] - v) <= Math.abs(a[0] - v))) return { value: e[0], mm: e[1], above: false };
  return { value: a![0], mm: a![1], above: true };
}

/** Is a motion's moving body a declared tool envelope rather than a CAD solid? */
export function envelopeName(m: Motion): string | null {
  if (m.envelope && typeof m.envelope === "object") {
    const n = (m.envelope as { name?: unknown }).name;
    if (typeof n === "string") return n;
  }
  const k = m.moving.find((x) => x.startsWith("@env:"));
  return k ? k.slice(5) : null;
}

/** The guaranteed gap at one position. The envelope is what the measured positions prove, straight from point to point: on a line between two of
 * its points it is still proven, outside of them nothing is. Where two points stand at one position, the lower one counts. */
export function guaranteedAt(envelope: [number, number][] | null, v: number): number | null {
  if (!envelope?.length || v < envelope[0][0] || v > envelope[envelope.length - 1][0]) return null;
  let low: number | null = null;
  for (let i = 1; i < envelope.length; i++) {
    const [a, da] = envelope[i - 1], [b, db] = envelope[i];
    if (v < a || v > b) continue;
    const d = b === a ? Math.min(da, db) : Math.min(Math.max(da, db), da + ((db - da) * (v - a)) / (b - a));
    low = low === null ? d : Math.min(low, d);
  }
  return low;
}

export interface Reading {
  at: number;
  /** whose gap all of these figures are: one pair's, never mixed */
  pair: string[] | null;
  /** what was measured at this very position (or, when asked with a reach, at the nearest one within it) */
  measured: { at: number; mm: number; above: boolean; limit: number | null; overlap?: boolean | null } | null;
  guaranteed: number | null;
  required: number | null;
  /** required less measured, when that is positive. Only for a measured gap that is there: a guaranteed one can be smaller than the real gap, and at 0 two
   * parts can be inside each other, which is no distance */
  missing: number | null;
  /** what the checker states for this position */
  states: IntervalKind[];
}
/** Everything that is known at one position of the way, and nothing that is not: no value is made up between two measured positions. */
export function readAt(m: Motion, s: Series | undefined, envelope: [number, number][] | null, asked: number | null | ((at: number) => number | null), v: number, reach = 1e-9): Reading {
  const pose = s ? nearestPose(s, v) : null;
  const measured = pose && Math.abs(pose.value - v) <= reach ? { at: pose.value, mm: pose.mm, above: pose.above, limit: s!.limit, overlap: m.tracks.sampled.find((x) => x.value === pose.value && noGap(x.distance_mm) && samePair(x.pair, s!.pair))?.overlap ?? null } : null;
  const at = measured ? measured.at : v;
  const required = typeof asked === "function" ? asked(at) : asked;
  const missing = measured && !measured.above && !noGap(measured.mm) && required !== null && required - measured.mm >= 1e-6 ? required - measured.mm : null;
  const states = certifiedAt(certifiedRows(m.tracks.certified)[0].intervals, at).filter((i) => !s || !i.pair?.length || samePair(i.pair, s.pair));
  return { at, pair: s?.pair ?? null, measured, guaranteed: guaranteedAt(envelope, at), required, missing, states: states.map((i) => i.kind) };
}

/** The pair a position is about: the one whose stretch it lies in (the tightest one first), else the tightest pair of the movement. */
export function pairAt(m: Motion, v: number): string[] | null {
  const tight = limitingView(m).pair;
  const here = certifiedAt(certifiedRows(m.tracks.certified)[0].intervals, v).filter((i) => i.kind !== "proved_clear" && i.kind !== "contact_window" && i.pair?.length);
  return here.length ? (here.find((i) => samePair(i.pair, tight)) ?? here[0]).pair! : tight;
}

/** What is known at a position, of one pair: the one on screen when it is given, else pairAt. The guaranteed gap belongs to the tightest pair alone. */
export function readShown(m: Motion, v: number, shown: string[] | null, reach: number): Reading {
  const lim = limitingView(m);
  const pair = shown ?? pairAt(m, v);
  const own = sampledSeries(m).filter((x) => samePair(x.pair, pair) && !x.scenario);
  const s = own.find((x) => x.limiting) ?? own[0] ?? (pair ? { key: "", pair, points: [], above: [], limit: null, runs: [], limiting: false, first: false } : undefined);
  const r = readAt(m, s, s?.limiting || (!own.length && samePair(pair, lim.pair)) ? lim.envelope : null, (at) => limitAt(m, pair, at), v, reach);
  return { ...r, pair };
}
