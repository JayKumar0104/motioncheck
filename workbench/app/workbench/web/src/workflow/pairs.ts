/** A comparison told pair by pair (pure; tested in pairs.test.ts). A difference is given only within one pair of parts: the smallest gap of a check can be of
 * another pair after a change, and the difference of two different pairs says nothing about either (found by a first user, "+0.700 mm"). */
import type { ComparisonRow } from "../contract";
import { fmtGap, fmtMm, noGap } from "../format";

interface Side {
  value_mm?: number | null;
  margin_mm?: number | null;
  status?: string | null;
  /** the server's word: is it an overlap? */
  overlap?: boolean | null;
}
export interface PairEntry {
  item: string;
  label?: string;
  pair: string[] | null;
  requirement_mm?: number | null;
  /** the two results can ask for different gaps */
  requirement_before_mm?: number | null;
  requirement_after_mm?: number | null;
  before: Side | null;
  after: Side | null;
  at_before?: { at_stroke_mm?: number } | null;
  at_after?: { at_stroke_mm?: number } | null;
  roles?: string[];
}
export interface PairLine {
  key: string;
  pair: string[] | null;
  before: string;
  after: string;
  required: string;
  /** null: there is no such number, and `why` says why */
  change: string | null;
  why: string | null;
  role: string;
}
const none = (s: Side | null) => noGap(s?.value_mm);
/** A 0 is an overlap only when the server has seen one; a margin that is more than the requirement is no witness of it. */
const gap = (s: Side | null): string => (typeof s?.value_mm !== "number" ? "not measured" : fmtGap(s.value_mm, s.overlap));
/** Why a pair stands in the table, in sentences. On a way only positions were measured: a smallest gap is the smallest measured one, and says so. */
function role(e: PairEntry): string {
  const has = (r: string) => (e.roles ?? []).includes(r);
  const failed = has("fails_now") && has("failed_before") ? "Fails before and after." : has("fails_now") ? "Fails after the change." : has("failed_before") ? "Failed before." : "";
  const [b, a] = [has("limiting_before"), has("limiting_after")];
  const moving = typeof e.at_before?.at_stroke_mm === "number" || typeof e.at_after?.at_stroke_mm === "number";
  const small = !a && !b ? "" : `Smallest ${moving ? "measured " : ""}gap ${a && b ? "before and after" : a ? "after the change" : "before the change"}.`;
  return [failed, small].filter(Boolean).join(" ");
}

/** The pairs of one check, those that fail or failed first. */
export function pairLines(entries: PairEntry[] | undefined): PairLine[] {
  const rank = (e: PairEntry) => ((e.roles ?? []).includes("fails_now") ? 0 : (e.roles ?? []).includes("failed_before") ? 1 : 2);
  return [...(entries ?? [])].sort((a, b) => rank(a) - rank(b)).map((e) => {
    const [b, a] = [e.requirement_before_mm, e.requirement_after_mm], two = typeof b === "number" && typeof a === "number" && b !== a;
    const req = typeof e.requirement_mm === "number" ? e.requirement_mm : null;
    const both = typeof e.before?.value_mm === "number" && typeof e.after?.value_mm === "number";
    const over = none(e.before) || none(e.after);
    return {
      key: e.item, pair: e.pair, before: gap(e.before), after: gap(e.after), required: two ? `${fmtMm(b)} before, ${fmtMm(a)} after` : req === null ? "–" : fmtMm(req),
      change: both && !over ? fmtMm(e.after!.value_mm! - e.before!.value_mm!, { signed: true }) : null,
      why: both && !over ? null : over ? "Where a gap reads 0 there is no difference in millimetres to give" : "This pair was not measured on both sides",
      role: role(e),
    };
  });
}

/** Below the pairs of a movement, once: only positions were measured. */
export const measuredOnly = (entries: PairEntry[] | undefined): boolean => (entries ?? []).some((e) => typeof e.at_before?.at_stroke_mm === "number" || typeof e.at_after?.at_stroke_mm === "number");

/** Without the pairs: the two smallest gaps and whether they are of the same pair. */
export function limitingItems(r: ComparisonRow): { before: string[] | null; after: string[] | null; same: boolean } {
  const m = (r.margin as { nominal?: { item_before?: string | null; item_after?: string | null } } | undefined)?.nominal;
  const of = (x: string | null | undefined) => (x && x.split(" | ").length === 2 ? x.split(" | ") : null);
  const before = of(m?.item_before), after = of(m?.item_after);
  return { before, after, same: !before || !after || [...before].sort().join() === [...after].sort().join() };
}

/** What changed about a part. A part of another shape has no "same place": its middle moves when it only gets shorter. Equal volume and size are no proof of the same
 * shape (browser review of rc4, N1). */
export function partChange(p: { change: string; same_shape?: boolean | null; same_place?: boolean | null; what?: string | null }): string {
  if (p.what) return p.what;
  if (p.same_shape === false) return "other shape";
  return p.same_place === false || p.change === "moved" ? "moved: same volume and size at another place; whether a feature changed isn't known" : p.change;
}
