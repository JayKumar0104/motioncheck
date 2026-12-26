/** What a page may say with a number about a check: one statement, all of it from one row of the result (motioncheck/statements.py). The server puts a statement together; here it is
 * chosen, by its place, and printed. Nothing is filled in from another field: a row without a value has no number on the page, one without a limit asks for nothing. The browser review of
 * rc3 (B2) is why: the room that a screw needs stood beside the distance between board and case, and a PASS read "0.100 mm missing". (Tested in statement.test.ts.) */
import type { Finding, Located, Measurement, Motion, Statement, Vec3 } from "../contract";
import { fmtLower, fmtLowerMm, fmtMm, MINUS, noGap, overlapOf, zeroPhrase, zeroText, type Overlap } from "../format";
import { fmtTogether } from "./product";

type Name = (key: string) => string;
type Pair = readonly string[] | null | undefined;
export const samePair = (a: Pair, b: Pair): boolean => !!a?.length && a.length === b?.length && [...a].sort().join("|") === [...b].sort().join("|");

const NOTHING: Statement[] = [];
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const orNum = (v: unknown): boolean => v === null || v === undefined || isNum(v);
const pairOr = (v: unknown): boolean => v === null || v === undefined || (Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "string"));
/** A row that is not whole is dropped, not repaired. */
export function whole(v: unknown): v is Statement {
  const s = v as Statement | null;
  return !!s && typeof s === "object" && ["deciding", "first", "other"].includes(s.role) && typeof s.quantity === "string" && typeof s.says === "string" && ["mm", "deg", "count"].includes(s.unit) && ["min", "max"].includes(s.sense)
    && [s.value, s.limit, s.difference, s.overlap_mm].every(orNum) && pairOr(s.between) && (s.at == null || (typeof s.at === "object" && isNum(s.at.value)));
}
export const statementsOf = (f: Finding | null | undefined): Statement[] => (Array.isArray(f?.statements) ? f.statements.filter(whole) : NOTHING);
/** Has the check an answer? Only then is what a row lacks or has left one. Beside every other verdict (not settled, not finished, not run, a word that this page does not know) its number is told as what
 * it is (walk `cards` on the frozen rc4: "To spare 0.200" beside INCONCLUSIVE). A recorded result or a trial keeps its verdict, and that is marked as recorded. */
export const answers = (f: Pick<Finding, "verdict"> | null | undefined): boolean => f?.verdict === "PASS" || f?.verdict === "FAIL";
export const NO_ANSWER = "This was measured; it is no answer.";
/** The row that decides: its status is the verdict of the finding. Beside a FAIL no row that passes stands in its place, whatever the order in the result (test set C on rc3: "to spare 0.200" beside
 * FAIL); when none has the verdict, there is none. */
export function deciding(f: Finding | null | undefined): Statement | null {
  const all = statementsOf(f), lead = all.find((s) => s.role === "deciding") ?? null, v = f?.verdict;
  if (v === "FAIL") return [lead, ...all.filter((s) => s.role === "first"), ...all].find((s) => s?.status === "FAIL") ?? null;
  if (v === "PASS") return lead?.status === "FAIL" ? null : lead;
  return lead; // no answer: the row that was looked at, and it decides nothing (answers)
}
export const firstStatement = (f: Finding | null | undefined): Statement | null => statementsOf(f).find((s) => s.role === "first") ?? null;
/** A distance between two parts. Only this one can be measured again on the model; the room of a screw, an offset, a tilt or the gap under a board is another quantity between the same two parts. */
export const isGap = (s: Statement | null | undefined): s is Statement & { between: string[] } => !!s && s.quantity === "gap" && s.between?.length === 2;

type View = { kind: string; exact: boolean; pair: string[]; mark: { value: number } } | null | undefined;
/** The statement of the place on screen: same parts, same position. Between two recorded places, or when the row of this one is not there, none. */
export function inView(f: Finding | null | undefined, view: View): Statement | null {
  if (!view) return deciding(f);
  if (!view.exact) return null;
  // that two parts overlap is said of them on this way, wherever its depth was measured; a distance belongs to its own position
  const here = statementsOf(f).filter((s) => isGap(s) && !s.scenario && samePair(s.between, view.pair) && (s.overlap || (s.at && Math.abs(s.at.value - view.mark.value) <= 1e-6)));
  return here.find((s) => (s.role === "first") === (view.kind === "first")) ?? here[0] ?? null;
}

/** Is the margin block of a finding about the same row as its deciding statement: same parts, same value, same limit? Only then may its numbers stand beside each other (the block of a board on its
 * mounts held the room of the screw against the gap under the board). A result without statements has nothing to compare with; a board's block is then not used at all. */
export function marginFits(f: Finding): boolean {
  const s = deciding(f), m = f.margin, near = (a: unknown, b: unknown) => isNum(a) && isNum(b) && Math.abs(a - b) <= 2e-6;
  if (!s) return f.kind !== "pcb_mounting";
  if (s.value === null) return m?.value_mm == null;
  return isGap(s) && !!m && samePair(m.pair, s.between) && near(m.value_mm, s.value) && (s.limit === null || near(m.requirement_mm, s.limit));
}

/** The gap that is asked for between this pair at this position: its own row's, or null. A lift-off asks for less near its seat, and only against the part it sits on: where its limits differ, or
 * at the border of two of them, the page does not choose. */
export function limitAt(m: Motion | null | undefined, pair: Pair, v: number): number | null {
  if (!pair?.length) return null;
  const rows = (m?.pairs ?? []).filter((r) => samePair(r.pair, pair));
  if (rows.some((r) => r.contact === "end_of_travel")) return null; // it is asked to be touched, not to keep a gap
  const here = rows.length ? rows.map((r) => r.requirement_mm) : (m?.limits ?? []).filter((l) => v >= l.lo - 1e-9 && v <= l.hi + 1e-9).map((l) => l.mm);
  return isNum(here[0]) && here.every((x) => x === here[0]) ? here[0] : null;
}
/** The pieces of a lift-off's way on which every other part needs the same gap. */
export function limitPieces(m: Motion): { lo: number; hi: number; mm: number }[] {
  const all = m.limits ?? [], cuts = [...new Set(all.flatMap((l) => [l.lo, l.hi]))].sort((a, b) => a - b);
  const out: { lo: number; hi: number; mm: number }[] = [];
  for (let i = 1; i < cuts.length; i++) {
    const [lo, hi] = [cuts[i - 1], cuts[i]], here = all.filter((l) => l.lo <= lo && l.hi >= hi).map((l) => l.mm), last = out[out.length - 1];
    if (!here.length || here.some((x) => x !== here[0])) continue;
    if (last && last.hi === lo && last.mm === here[0]) last.hi = hi;
    else out.push({ lo, hi, mm: here[0] });
  }
  return out;
}

/** What the gap measured on the model needs: the limit of the statement on screen when it is of these two parts as drawn, else that of their own row at this position; null: not said, or nothing but no overlap. */
export function askedFor(f: Finding | null | undefined, m: Motion | null | undefined, pair: Pair, view: View, value: number): number | null {
  if (deciding(f)?.status === "FAIL" && deciding(f)?.scenario) return null; // the drawn parts are not what the limit was held against
  const s = m ? (view ? inView(f, view) : null) : deciding(f);
  return (isGap(s) && !s.scenario && samePair(s.between, pair) ? s.limit : limitAt(m, pair, value)) || null;
}

/** Values of one statement together: as many decimals as it takes to tell them apart. */
function written(s: Pick<Statement, "unit">, values: (number | null | undefined)[]): string[] {
  if (s.unit === "count") return values.map((v) => (isNum(v) ? v.toFixed(0) : ""));
  const text = fmtTogether(values, s.unit === "deg" ? null : "mm");
  return values.map((v, i) => (isNum(v) ? text[i] + (s.unit === "deg" ? "°" : "") : ""));
}
const cap = (t: string) => t[0].toUpperCase() + t.slice(1);
/** "hole at (−15.00, 0.00)": the hole or screw, with the page's own minus sign. A name alone can stand for all the holes of a board: then its place is said with it. */
export function ofText(s: Statement | null | undefined): string | null {
  if (!s?.of) return null;
  const at = !/\(/.test(s.of) && s.point_mm?.length === 3 ? ` at (${s.point_mm.map((v) => v.toFixed(2).replace(/^-(?=0\.00$)/, "")).join(", ")})` : "";
  return (s.of + at).replace(/([(,]\s*)-(?=\d)/g, `$1${MINUS}`);
}
/** The place of a finding: that of its deciding row, or none. The result's own place can be another row's: the first hole of a board while the third one is bad, or the first violation of a way that
 * is worst at another part (test set C on rc3). A result without rows has its own. */
export function spotOf(f: Finding, m: Motion | null): Located | undefined {
  const s = deciding(f), p = s?.point_mm, w = f.where?.xyz_mm;
  if (!statementsOf(f).length) return f.where;
  if (!s || p?.length !== 3) return undefined;
  if (w && p.every((x, i) => Math.abs(x - w[i]) <= 2e-6)) return f.where;
  return { xyz_mm: p as Vec3, json_path: s.row, ...(m && s.between ? { pair: s.between } : {}), ...(m && s.at ? { value: s.at.value } : {}) };
}
/** A declared end stop: contact is asked for where the way ends, and nowhere before. Its limit of 0 is no gap that has to be kept. */
export const isStop = (s: Pick<Statement, "quantity"> | null | undefined): boolean => s?.quantity === "stop_gap" || s?.quantity === "stop_early";
/** The row of a pair that no stated tolerance touches, and that has less room than the worst case of those that one does: it decides, and it is so in every case. */
export const isFixed = (s: Pick<Statement, "row"> | null | undefined): boolean => !!s?.row?.endsWith(".lower_margin_not_affected_by_tolerances");
/** "Room for the screw in its hole": what is stated, when it is not simply the gap between two parts. */
export const whatOf = (s: Statement): string | null => (s.quantity === "gap" ? null : cap(s.says));

export interface Card {
  /** the quantity, when it is not a gap between two parts */
  what: string | null;
  actual: string;
  required: string | null;
  rest: string | null;
  /** "Missing"; "Too much" of something that has an upper limit; "To spare" */
  restName: string | null;
  short: boolean | null;
}
const restName = (s: Pick<Statement, "side" | "sense">) => (s.side === "spare" ? "To spare" : s.side !== "missing" ? null : s.sense === "max" ? "Too much" : "Missing");
/** A statement as three numbers, or null when its row has no value. `answer`: does the check have one? If not, nothing is missing and nothing is left. */
export function cardOf(s: Statement | null, answer = true): Card | null {
  const c = numbersOf(s);
  return c && !answer ? { ...c, rest: null, restName: null, short: null } : c;
}
function numbersOf(s: Statement | null): Card | null {
  const gap = s?.quantity === "gap";
  if (!s || (!isNum(s.value) && !(gap && s.overlap) && !isNum(s.at_least_mm))) return null;
  const none = gap && s.limit === 0; // an overlap is all that is asked about
  const [a, l, d] = written(s, [s.value, s.limit, s.difference]);
  const required = isStop(s) ? "contact at the end of the way" : s.limit === null ? null : none ? "no overlap" : gap ? l : `${s.sense === "max" ? "at most" : "at least"} ${l}`;
  const short = s.side === null ? (s.status === "FAIL" ? true : null) : s.side === "missing";
  if (gap && s.overlap) return { what: null, actual: "overlap", required, rest: null, restName: null, short: s.limit === null && s.status !== "FAIL" ? null : true };
  if (!isNum(s.value)) {
    // proven, not measured: what is left is a bound, too, and is rounded down like it
    const left = isNum(s.limit) && !none ? Number((s.at_least_mm! - s.limit).toFixed(9)) : 0, some = left >= 1e-3;
    return { what: whatOf(s), actual: `at least ${fmtLowerMm(s.at_least_mm, { decimals: 3 })}`, required, rest: some ? `at least ${fmtLower(left, { decimals: 3 })} mm` : null, restName: some ? "To spare" : null, short };
  }
  const actual = gap && noGap(s.value) ? zeroText(s.overlap) : `${s.at_most ? "at most " : ""}${a}`;
  // a recorded 0 between two parts stands for up to 0.0001 mm: what is missing is not known to the last digit
  const told = !none && s.difference !== null && s.side !== null && !(gap && noGap(s.value)) && s.difference >= RESOLUTION;
  return { what: whatOf(s), actual, required, rest: told ? `${s.difference_at_least ? "more than " : ""}${d}` : null, restName: told ? restName(s) : null, short };
}
/** The server calls a distance exact to this (server/measure.py, EXACT_MM): a smaller difference is neither missing nor to spare. */
export const RESOLUTION = 1e-6;

/** What was measured on the model just now, beside the gap that this pair needs at this position, or beside none. */
export function liveCard(m: Pick<Measurement, "distance_mm" | "overlap" | "exact">, limit: number | null, answer = true): Card {
  const d = m.distance_mm, left = limit === null ? null : limit - d;
  const s = { row: "", role: "other", status: "", quantity: "gap", says: "gap", between: null, of: null, value: d, unit: "mm", at_most: !m.exact, overlap: overlapOf(m), overlap_mm: null, limit, sense: "min",
    difference: left === null ? null : Math.abs(left), side: left === null || Math.abs(left) < RESOLUTION ? null : left > 0 ? "missing" : "spare", at: null, point_mm: null } satisfies Statement;
  const c = cardOf(s, answer)!;
  if (!answer) return c;
  // here the 0 was measured to 0.000001 mm: the whole requirement is missing, unless the parts are inside each other
  return noGap(d) && !s.overlap && limit ? { ...c, rest: fmtTogether([limit], "mm")[0], restName: "Missing", short: true } : c;
}

const bigger = (limit: string, s: Statement) => `at ${s.sense === "max" ? "most" : "least"} ${limit} is ${s.sense === "max" ? "allowed" : "needed"}`;
/** One statement as a sentence without its full stop. */
export function tellOne(s: Statement, name: Name): string | null {
  const c = cardOf(s);
  if (isStop(s)) {
    const [a, b] = s.between?.length === 2 ? s.between.map(name) : ["the part", null], to = `its end stop${b ? ` ${b}` : ""}`, ask = "contact is asked for at the end of the way";
    return s.quantity === "stop_gap" ? `${a} does not reach ${to}: ${c ? `${c.actual} is left` : "how much is left is not recorded"}; ${ask}` : `${a} runs into ${to} ${c ? `${c.actual} before the end of the way` : "before the end of the way; how far before is not recorded"}; ${ask}`;
  }
  if (!c) return null;
  const [, l] = written(s, [s.value, s.limit, s.difference]), of = s.scenario ? ` (${s.scenario})` : "";
  if (isGap(s)) {
    const [a, b] = s.between.map(name);
    if (noGap(s.value) || s.overlap) return `${a} and ${b} ${zeroPhrase(s.overlap as Overlap)}${s.limit ? `; ${l} is needed between them` : ""}${of}`;
    return `${a} and ${b} are ${c.actual} apart${s.limit ? `; ${l} is needed` : ""}${of}`;
  }
  const tail = s.limit === null ? "" : s.unit === "count" ? `, ${s.sense === "max" ? "at most" : "at least"} ${l} asked for` : `; ${bigger(l, s)}`;
  // a name stays as it is written; only the words "hole at" begin like a sentence
  return `${s.of ? `${/^hole at /.test(s.of) ? cap(ofText(s)!) : ofText(s)}, ${s.says}` : cap(s.says)}: ${c.actual}${tail}${of}`;
}
/** Two statements about the same thing: same quantity of the same parts or the same hole. Only then is a difference of the two one of this thing. */
export const sameThing = (a: Statement, b: Statement): boolean =>
  a.quantity === b.quantity && a.unit === b.unit && a.sense === b.sense && (a.between || b.between ? samePair(a.between, b.between) : true) && (a.quantity === "gap" || a.of === b.of);
/** Does this row say the same as the verdict beside it? Else it is of another half of the check, and has no place there. */
export const agrees = (s: Statement, verdict: string | null | undefined): boolean => (verdict === "FAIL" ? s.status === "FAIL" : verdict === "PASS" && s.status !== "FAIL");
/** One side of a comparison: what is left or missing of its own limit; of something that is not a gap between two parts also what it is. */
export function sideText(s: Statement | null | undefined, verdict: string | null | undefined): string | null {
  const c = cardOf(s ?? null);
  if (!s || !c || verdict == null) return null;
  if (verdict !== "PASS" && verdict !== "FAIL") return `${c.what ? `${c.what}${s.of ? `, ${ofText(s)}` : ""}: ` : ""}${c.actual} measured, no answer`;
  if (!agrees(s, verdict)) return null;
  const rest = c.rest && c.restName ? `${c.rest} ${c.restName.toLowerCase()}` : null;
  if (s.quantity === "gap") return rest ?? c.actual;
  return `${c.what}${s.of ? `, ${ofText(s)}` : ""}: ${c.actual}${c.required ? `, ${c.required}` : ""}`; // of a board: which hole it is
}
/** What was asked for on the two sides of a comparison: one number when both ask for the same, both by name when not. */
export function requiredText(before: Statement | null | undefined, after: Statement | null | undefined): string | null {
  if ((before && before.quantity !== "gap") || (after && after.quantity !== "gap")) return null; // each stands with its own side
  const asked = (s: Statement | null | undefined) => (!s || s.limit === null ? null : s.limit === 0 ? "no overlap" : written(s, [s.limit])[0]);
  const [a, b] = [asked(before), asked(after)];
  if (a && b) return a === b && before!.limit === after!.limit ? a : before!.limit === 0 || after!.limit === 0 ? `${a} before, ${b} after` : written(before!, [before!.limit, after!.limit]).map((x, i) => `${x} ${i ? "after" : "before"}`).join(", ");
  return a ? `${a} before` : b ? `${b} after` : null;
}
/** What else of this check is not met: the other failing rows, each by itself. The first violation of a way is told with the way. */
export const alsoFailing = (f: Finding, name: Name): string[] =>
  statementsOf(f).filter((s) => s.role === "other" && s.status === "FAIL").flatMap((s) => tellOne(s, name) ?? []);

/** In a list: what is left (+) or missing (−) of the statement's own limit. */
export function leftText(s: Statement | null): string | null {
  const c = cardOf(s);
  if (!s || !c) return null;
  if (s.quantity === "gap" && s.overlap) return "overlap";
  if (s.difference === null || s.side === null || s.limit === 0) return null;
  return `${s.side === "missing" ? MINUS : "+"}${s.unit === "mm" ? fmtMm(s.difference) : written(s, [s.difference])[0]}`;
}
