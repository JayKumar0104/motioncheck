/** A finding told to a designer: what happens, where on the way, how much room there is, how much is needed, how much is missing. Pure
 * functions over the evidence document (tested in story.test.ts). Nothing here decides or changes a verdict: every number is the result's own, with its limit from one
 * statement of it (statement.ts), or a distance measured at the pose on screen, and what is not known is said to be not known. */
import type { Correction, EvidenceDoc, Finding, Interval, Measurement, Motion, Statement } from "../contract";
import { fmtLowerMm, fmtParam, noGap, unitLabel, zeroPhrase } from "../format";
import { kept, provenText } from "./coverage";
import { homeEvent, motionEvents, pairText, type EventView } from "../store/logic";
import { fmtTogether } from "./product";
import { answers, cardOf, deciding, inView, isFixed, isGap, limitAt, liveCard, samePair as same, tellOne } from "./statement";

type Name = (key: string) => string;

/** What a check is, in words. */
const KIND: Record<string, string> = {
  move: "Straight move", insertion: "Straight move", swing: "Rotation about a hinge", tool_approach: "Tool access to a screw",
  lift_off: "Lift off a seat", slide: "Slide along guides", clearance: "Gap at rest", op_clearance: "Gap at rest", interference: "No overlap at rest",
  pcb_mounting: "Board on its mounts", procedure: "Steps in order", usb_mating: "USB plug and socket",
};
export const kindText = (kind: string): string => KIND[kind] ?? kind.replace(/_/g, " ");

/** One part of the way in which a pair is too close, overlaps, or was not settled. */
export interface Stretch {
  from: number;
  to: number;
  kind: "close" | "overlap" | "open";
  pair: string[] | null;
  /** where inside it the two parts overlap */
  overlap?: [number, number];
  /** what the checker left open directly beside it, for the same pair: neither proven clear nor a violation */
  open?: [number, number][];
  /** where the measured distances cross the requirement itself, interpolated by the server between two measured positions; null: not shown by them */
  about?: [number, number] | null;
  /** the gap that is asked for, from the row that the stretch comes from; null: the row does not say it */
  required: number | null;
  /** what was found: below this value (the requirement less the checker's band), and that band, both from one correction */
  below?: number | null;
  band?: number | null;
}

/** The parts of the way that need attention, in the order in which they are met, one per pair and place. Intervals that the checker left
 * open beside a violation of the same pair (the threshold's own neighbourhood) belong to it and are not told twice. */
export function stretches(m: Motion | null, f: Finding | null = null): Stretch[] {
  if (!m) return [];
  const seen = new Set<string>();
  const list = m.tracks.certified.filter((iv: Interval) => {
    if (!["violation", "interference", "unproved"].includes(iv.kind)) return false;
    const k = [iv.kind, iv.lo, iv.hi, iv.pair?.join("|")].join(" ");
    return seen.has(k) ? false : (seen.add(k), true);
  });
  const out: Stretch[] = [];
  // the limit of the interval's own row; a result that gives none with the interval has it with the pair, when it is the same on the whole of the interval
  const asked = (iv: Interval): number | null => {
    if (iv.requirement_mm !== undefined) return iv.requirement_mm;
    const [a, b] = [limitAt(m, iv.pair, iv.lo), limitAt(m, iv.pair, iv.hi)];
    return a === b ? a : null;
  };
  for (const iv of list.filter((i) => i.kind === "violation")) out.push({ from: iv.lo, to: iv.hi, kind: "close", pair: iv.pair ?? null, required: asked(iv) });
  for (const iv of list.filter((i) => i.kind === "interference")) {
    const into = out.find((s) => (same(s.pair, iv.pair) || (!s.pair && !iv.pair)) && iv.lo >= s.from - 1e-6 && iv.hi <= s.to + 1e-6);
    if (into) {
      into.kind = "overlap";
      into.overlap = into.overlap ? [Math.min(into.overlap[0], iv.lo), Math.max(into.overlap[1], iv.hi)] : [iv.lo, iv.hi];
    } else out.push({ from: iv.lo, to: iv.hi, kind: "overlap", pair: iv.pair ?? null, overlap: [iv.lo, iv.hi], required: asked(iv) });
  }
  const step = Math.abs(m.param.max - m.param.min) * 2e-3 + 0.01;
  for (const iv of list.filter((i) => i.kind === "unproved")) {
    const beside = out.find((s) => s.kind !== "open" && same(s.pair, iv.pair) && iv.lo <= s.to + step && iv.hi >= s.from - step);
    if (!beside) out.push({ from: iv.lo, to: iv.hi, kind: "open", pair: iv.pair ?? null, required: asked(iv) });
    else {
      const open = (beside.open ??= []), last = open[open.length - 1];
      if (last && iv.lo <= last[1] + 1e-6 && iv.hi >= last[0] - 1e-6) open[open.length - 1] = [Math.min(last[0], iv.lo), Math.max(last[1], iv.hi)];
      else open.push([iv.lo, iv.hi]);
    }
  }
  for (const s of out) {
    const c = f?.changes?.find((x) => same(x.pair, s.pair)), e = c?.stretches?.find((x) => x.from <= s.to + step && x.to >= s.from - step);
    if (e?.about) s.about = [e.about.from, e.about.to];
    if (typeof e?.below_mm === "number") {
      s.below = e.below_mm;
      s.band = typeof c?.requirement_mm === "number" ? c.requirement_mm - e.below_mm : null;
    }
  }
  return out.sort((a, b) => a.from - b.from || a.to - b.to);
}

/** The worst first: parts that run into each other, then parts that come too close, then what is not settled. */
export const worstFirst = (list: Stretch[]): Stretch[] => {
  const rank = { overlap: 0, close: 1, open: 2 };
  return [...list].sort((a, b) => rank[a.kind] - rank[b.kind] || a.from - b.from);
};

/** Does the checker state an overlap of this pair at this position? A stretch of kind "interference" always rests on a measured common volume (evidence.py). */
export function overlapAt(m: Motion | null, pair: readonly string[] | null | undefined, v: number): boolean | null {
  return m?.tracks.certified.some((i) => i.kind === "interference" && v >= i.lo - 1e-6 && v <= i.hi + 1e-6 && (!i.pair?.length || same(i.pair, pair))) ? true : null;
}
const markOverlap = (m: Motion | null, k: { overlap?: boolean | null; pair?: string[]; value: number } | null | undefined): boolean | null => (k ? (k.overlap ?? overlapAt(m, k.pair, k.value)) : null);

/** "First contact" when the checker calls it a contact or an overlap, else "First violation": a distance that reads 0 alone does not say that the parts touch. */
export function firstWord(m: Motion | null): string {
  const kind = (m?.first_failure?.kind ?? "").toLowerCase();
  return /^interference|^contact|undeclared_contact|^touch/.test(kind) || m?.first_failure?.overlap ? "First contact" : "First violation";
}

/** The place with the least room, by what it is: where the parts overlap there is no gap to be the smallest. */
export function smallWord(m: Motion | null, f: Finding | null = null): string {
  const w = m?.worst ?? m?.limiting, row = f && w?.pair ? inView(f, { kind: "worst", exact: true, pair: w.pair, mark: w }) : null;
  if (row?.status !== "PASS" && noGap(w?.distance_mm ?? w?.worst_observed_mm) && (markOverlap(m, w) || row?.overlap)) return "No gap left";
  // what decides is a tolerance case, and the way was measured with the parts as drawn
  if (deciding(f)?.scenario) return "Smallest gap as drawn";
  // beside a FAIL the gap that the result calls closest can be one that passes: what fails there is a contact or an overlap that has no gap
  return f?.verdict === "FAIL" && row?.status === "PASS" ? "Smallest gap elsewhere" : "Smallest measured gap";
}

/** A place on the way: "12.500 mm"; when the travel does not start at 0 also how far from its start. */
export function wayText(m: Motion, v: number, digits = 2): string {
  const at = fmtParam(v, m.param.unit, { decimals: digits });
  return Math.abs(m.param.min) < 1e-9 || m.param.unit !== "mm" ? at : `${fmtParam(v - m.param.min, m.param.unit, { decimals: digits })} after the start`;
}
export function spanText(m: Motion, a: number, b: number, digits = 2): string {
  const off = m.param.unit === "mm" ? m.param.min : 0;
  const n = (v: number) => (v - off).toFixed(digits).replace("-", "−");
  const u = m.param.unit === "deg" ? "°" : ` ${unitLabel(m.param.unit)}`;
  return Math.abs(b - a) < 5 * 10 ** -(digits + 1) ? `at ${n(a)}${u}` : `from ${n(a)} to ${n(b)}${u}`;
}
/** "over a 50.00 mm move", "over a 105° turn" */
export const wholeWay = (m: Motion): string =>
  m.param.unit === "deg" ? `over a ${(m.param.max - m.param.min).toFixed(0)}° turn` : `over a ${(m.param.max - m.param.min).toFixed(2)} mm move`;

const cap = (s: string) => (/^[a-z]+ [a-z]/.test(s) && !/[_\d]/.test(s.split(" ")[0]) ? s[0].toUpperCase() + s.slice(1) : s);
const mm = (v: number) => fmtTogether([v], "mm")[0];

/** One stretch in words: "shield_can runs into latch_boss from 10.00 to 18.00 mm". Where the server knows it, a stretch goes from the place where the
 * distance falls below the requirement to the place where it is back ("about": interpolated); what was found by the checker is said below it (foundText). */
export function stretchText(m: Motion, s: Stretch, name: Name): string {
  const than = s.required === null ? "allowed" : mm(s.required);
  const place = near(m, s);
  const [a, b] = s.pair?.length === 2 ? s.pair.map(name) : [null, null];
  if (s.kind === "overlap") {
    const o = s.overlap ?? [s.from, s.to];
    const wider = s.from < o[0] - 5e-3 || s.to > o[1] + 5e-3 ? `, and is closer than ${than} ${place}` : "";
    return a ? `${a} runs into ${b} ${spanText(m, o[0], o[1])}${wider}` : `Two parts overlap ${spanText(m, o[0], o[1])}`;
  }
  if (s.kind === "close") return a ? `${a} is closer than ${than} to ${b} ${place}` : `Two parts come too close ${place}`;
  return a ? `${a} and ${b}: not settled ${spanText(m, s.from, s.to)}` : `Not settled ${spanText(m, s.from, s.to)}`;
}

/** What the checker found: "found below 0.495 mm (the checker's band of 0.005 mm) from 60.61 to 74.39 mm". */
export function foundText(m: Motion, s: Stretch): string | null {
  if (typeof s.below !== "number" || s.kind === "open") return null;
  const band = s.band;
  return `found below ${mm(s.below)}${typeof band === "number" && band > 1e-6 ? ` (the checker's band of ${mm(band)})` : ""} ${spanText(m, s.from, s.to)}`;
}

/** What the checker left open beside a stretch: "not settled from 1.56 to 1.78 mm and from 8.22 to 8.25 mm". */
export function openText(m: Motion, s: Stretch): string | null {
  const list = (s.open ?? []).filter(([a, b]) => b - a >= 5e-3);
  return list.length ? `not settled ${list.map(([a, b]) => spanText(m, a, b)).join(" and ")}: neither proven clear nor a violation` : null;
}

/** Where a stretch lies: "from about 3.54 to 20.46 mm", or what the checker found when the crossing itself is not known. */
const near = (m: Motion, s: Stretch): string => (s.about ? spanText(m, s.about[0], s.about[1]).replace(/^from /, "from about ") : spanText(m, s.from, s.to));

/** The worst place of a failed movement in one line, with the stretch of this very pair: "battery_pack comes within 0.200 mm of retaining_rib at 4.38 mm; too close
 * from about 3.54 to 20.46 mm". When the first violation is another one it is a sentence of its own, with its own two parts: never one pair's place beside
 * another pair's name, and never "from there on" where the stretch ends. */
export function headline(f: Finding, m: Motion | null, name: Name): string | null {
  if (!m || f.verdict !== "FAIL" || f.aspect === "procedure") return null;
  const { first, smallest } = places(f, m), home = homeEvent(f, m);
  const at = home ? { ...home, exact: true } : smallest && inView(f, smallest)?.status !== "PASS" ? smallest : first;
  if (!at || at.pair.length !== 2) return null;
  const [a, b] = at.pair.map(name);
  const eps = 5e-3;
  const holds = (s: Stretch, v: number) => v >= s.from - eps && v <= s.to + eps;
  const own = stretches(m, f).filter((s) => s.kind !== "open" && same(s.pair, at.pair));
  const here = own.find((s) => holds(s, at.mark.value)) ?? null;
  const into = here?.overlap ?? own.find((s) => s.overlap)?.overlap;
  const st = inView(f, at), d = isGap(st) && !st.at_most && !st.scenario ? st.value : null;
  const beside = at.kind === "first" && !into && at.mark.kind === "undeclared_contact";
  const worst = beside ? `${a} touches ${b} outside the declared seat, at ${wayText(m, at.mark.value)}` : into ? `${a} runs into ${b} at ${wayText(m, into[0])}` : typeof d === "number" ? (noGap(d) ? `${a} and ${b} ${zeroPhrase(st!.overlap)}, at ${wayText(m, at.mark.value)}` : `${a} comes within ${mm(d)} of ${b} at ${wayText(m, at.mark.value)}`) : null;
  if (!worst) return null;
  const mine = !first || same(first.pair, at.pair);
  if (first && first.kind !== at.kind && first.pair.length === 2 && !(mine && here && holds(here, first.mark.value)) && first.mark.value < at.mark.value - eps)
    return `${worst}. The ${firstWord(m).toLowerCase()} is ${mine ? "" : `${first.pair.map(name).join(" to ")} `}at ${wayText(m, first.mark.value)}.`;
  // where the parts are inside each other all along the stretch, "too close" would say less than has just been said
  const wider = !!here && (!here.overlap || here.from < here.overlap[0] - eps || here.to > here.overlap[1] + eps);
  return wider && here.to - here.from >= eps ? `${worst}; too close ${near(m, here)}` : worst;
}

/** Is the amount of a suggestion worked out for a PASS? It is for the one face that it names: in a slot another face can be as close, and the result does not say so (the
 * server's text has that condition, always). So the page never calls it enough by itself: "at least". And only when the server says what it is made of and the parts add up to it: without that the amount is the
 * checker's smaller one, which only reaches the minimum. The page works out no amount of its own. */
export function enough(c: Correction): boolean {
  if (!c.contains || typeof c.amount_mm !== "number") return false;
  const parts = Object.values(c.contains).filter((v): v is number => typeof v === "number");
  return parts.length > 1 && Math.abs(parts.reduce((s, v) => s + v, 0) - c.amount_mm) <= 5e-4;
}

/** What the run recorded where two parts overlap. The volume is sampled; the amount is the checker's own for clearing this pair over the whole stretch,
 * not a distance at the position on screen. */
export function overlapFacts(f: Finding, m: Motion | null, pair: readonly string[] | null): { volume: string | null; clear: string | null } {
  // the run names the parts of a reason plainly ("shield_can"), the pairs have keys ("@1:shield_can"); two reasons that fit the names are told apart by nothing
  const plain = (k: string) => k.replace(/^@\d+:/, "");
  const fit = f.reasons.filter((x) => x.code === "interference" && x.moving && x.obstacle && same([plain(x.moving), plain(x.obstacle)], pair?.map(plain)));
  const r = fit.length === 1 ? fit[0] : undefined;
  const v = /common volume up to ([\d.]+) mm/.exec(r?.message ?? "")?.[1];
  const iv = r?.interval;
  const mg = f.margin;
  const own = f.changes?.find((c) => same(c.pair, pair));
  const req = own ? (own.requirement_mm ?? null) : same(mg?.pair, pair) ? (mg?.requirement_mm ?? null) : null;
  // The depth comes from the margin (overlap plus requirement), never from the amount, which holds more than that.
  const margin = own ? (own.margin_mm ?? null) : mg?.basis === "suggested_change" && same(mg.pair, pair) && typeof mg.margin_mm === "number" ? mg.margin_mm : null;
  const deep = margin === null || req === null ? null : -margin - req;
  // the amount for a PASS is the server's own number (it ran the checker for it); without it only what is missing is told, and called that
  const pass = own && enough(own) ? own.amount_mm! : null;
  const [n, d, q, p] = fmtTogether([deep === null ? null : -margin!, deep, deep === null ? null : req, pass], "mm");
  return {
    volume: v ? `common volume up to ${Number(v)} mm³${m && Array.isArray(iv) ? ` ${spanText(m, iv[0], iv[1])}` : ""}, sampled` : null,
    clear: deep !== null && deep > 1e-6 ? `${n} is missing: ${d} into the path and ${q} required${pass !== null ? `. A PASS needs a change of at least ${p}` : ""}` : null,
  };
}

/** The mark at the lower edge of the view: what is there, how much room there is, and where on the way: "Smallest measured gap: 1.000 mm" and "at 0.00 mm of the way".
 * The gap comes first and the position is never without its "at": "Smallest measured gap 0.00 mm" read as parts that touch (critic's third look, 2). */
export function markText(f: Finding | null, m: Motion, view: EventView | null, value: number, name: string, measured: Measurement | null = null): { what: string; where: string; range: string } {
  // the same number as the card: what the result records of this place; without a row of it, what is measured here
  const c = !f || !view?.exact ? null : (cardOf(inView(f, view)) ?? (measured && view.kind !== "scenario" ? liveCard(measured, null) : null)), open = c && !answers(f) ? ", no answer" : "";
  const deg = m.param.unit === "deg", end = (v: number) => fmtParam(v, m.param.unit, { minDecimals: 0 });
  return {
    what: !c || c.actual === "overlap" ? name + open : `${name}: ${c.actual}${open}`,
    where: `at ${fmtParam(value, m.param.unit, { decimals: 2 })} of the ${deg ? "turn" : "way"}`,
    range: `from ${end(m.param.min)} to ${end(m.param.max)}`,
  };
}

/** What stands below a smallest measured gap: only positions were measured. A proven value is shown when there is one (rounded down), else what is missing. */
export function betweenText(least: number | null, recorded: boolean, missing: string | null = null, where: string | null = null): string {
  // `missing`: what is missing at the measured position; who opens the gap by just that can fail again between two of them (test set C, 21)
  const more = missing ? ` So more than ${missing} can be missing.` : "";
  if (least !== null && least >= 0.001) return `Between the measured positions${where ? ` ${where}` : ""} at least ${fmtLowerMm(least, { decimals: 3 })} is certain${where ? "; elsewhere on the way the gap can be smaller" : ""}.${more}`;
  return `Between the measured positions the gap can be smaller.${more}${recorded ? " How small it can be is said only for a current result." : ""}`;
}

/** What happens, in one sentence: along a way its worst stretches, at rest the deciding statement of the result. */
export function sentence(f: Finding, m: Motion | null, name: Name): string {
  if (f.aspect === "procedure") {
    const first = (f.first as { operation?: string } | undefined)?.operation;
    return f.verdict === "PASS" ? "Every step of this sequence passes." : first ? `The sequence stops at the step ${first}.` : "This sequence does not pass.";
  }
  if (f.kind === "project_setup") return `This result holds no check${f.reasons[0]?.message ? `: ${f.reasons[0].message.replace(/\.$/, "")}` : ""}. Nothing was checked.`; // it stands for a result without any
  if (f.verdict === "ERROR") return `The check did not finish: ${f.reasons[0]?.message || "no reason was recorded"}.`;
  if (f.verdict === "NOT_RUN") return "This was not checked in this run.";
  if (f.verdict === "INCONCLUSIVE") {
    const why = f.reasons.find((r) => r.status !== "PASS")?.message ?? f.reasons[0]?.message;
    return `The checker could not settle this check${why ? `: ${why}` : ""}. That is not a pass.`;
  }
  const s = deciding(f), told = s && s.status === f.verdict ? tellOne(s, name) : null;
  if (f.verdict === "FAIL") {
    const bad = worstFirst(stretches(m, f).filter((x) => x.kind !== "open"));
    if (m && bad.length) {
      const say = bad.slice(0, 2).map((x) => stretchText(m, x, name));
      const more = bad.length - say.length;
      return `${say[0]}${say[1] ? `; also ${say[1]}` : ""}${more ? `, and ${more} more place${more > 1 ? "s" : ""}` : ""}, ${wholeWay(m)}.`;
    }
    const own = f.verdicts as { nominal?: unknown; tolerance?: unknown } | undefined;
    if (!told && own?.nominal === "PASS" && own.tolerance === "FAIL") return "As drawn the requirement is met; with the stated tolerances it is not.";
    return told ? `${told}.` : cap(`${f.reasons[0]?.message || "The requirement is not met"}.`);
  }
  // PASS: for how much of the way it holds is said only as far as the record says it (coverage.ts, kept)
  const k = kept(f, m), far = k === "all" ? " all the way" : k === "stop" ? " up to the end stop" : k ? `, ${k.where}` : "";
  if (m && told && isGap(s) && !s.scenario) {
    const [a, b] = s.between.map(name), c = cardOf(s)!;
    if (s.value === null) return `${m.group ? `${m.group.name}, all ${m.group.members.length} parts of it, keeps` : `${a} keeps`} the room that is needed${far}${k && typeof k === "object" ? `. It is ${c.actual} to ${b}, proven there` : `: ${c.actual} to ${b}, ${provenText(f, m)}`}; nothing had to be measured${s.limit ? `; ${c.required} is needed` : ""}.`;
    return `${m.group ? `${m.group.name}, all ${m.group.members.length} parts of it, keeps` : `${a} keeps`} the room that is needed${far}. The smallest measured gap is ${c.actual}, ${a} to ${b}${s.at ? ` at ${wayText(m, s.at.value)}` : ""}${s.limit ? `; ${c.required} is needed` : ""}.`;
  }
  return told ? `${told}.` : m && k ? (typeof k === "object" ? `The room that is needed is there, ${k.where}.` : `Every position of the way ${k === "stop" ? "up to the end stop " : ""}has the room that is needed.`) : "The requirement is met.";
}

/** Where the number of a card comes from. */
export function sourceOf(s: Statement, f: Finding | null = null, m: Motion | null = null): string {
  if (s.value === null && !s.overlap) return `${f ? provenText(f, m) : "proven by the checker"}; nothing had to be measured`;
  if (isFixed(s)) return "recorded by the checker as drawn; no stated tolerance touches these two parts, so it is the same in every case";
  if (s.scenario) return `recorded by the checker for this tolerance case: ${s.scenario.replace(/^tolerance case:\s*/, "")}. The parts are drawn without it`;
  if (s.overlap) return s.at ? "recorded by the checker: on this way the two parts are in the same place" : "recorded by the checker: the two parts are in the same place";
  return s.at_most ? "recorded by the checker as an upper bound: the real gap can be smaller" : "recorded by the checker";
}
export function sourceNow(m: Measurement, live = true): string {
  if (m.overlap) return `${live ? "found now" : "found before the server stopped answering"}: at this position both parts are in the same place`;
  if (!live) return `measured before the server stopped answering${m.exact ? "" : "; not proven to be the closest place"}`;
  return m.exact ? "measured now, exact at this position" : "closest place found at this position, not proven to be the closest";
}

/** The places a user can go to: the first violation (or contact), the smallest gap that was measured on the way, and the tolerance case that decides. The last one is never called the
 * smallest gap as drawn: that has a place of its own (browser review of rc5, documents, 10). */
export function places(f: Finding, m: Motion | null): { first: EventView | null; smallest: EventView | null; scenario: EventView | null } {
  const ev = motionEvents(f, m).map((e) => ({ ...e, exact: true }) as EventView), of = (kind: EventView["kind"]) => ev.find((e) => e.kind === kind) ?? null;
  return { first: of("first"), smallest: of("worst") ?? of("limiting"), scenario: of("scenario") };
}

/** What the verdict covers of the sizes: the drawn ones only, or the stated tolerances, too. It never says more than the result does. */
export function coverText(f: Finding, doc: Pick<EvidenceDoc, "verdict">): string | null {
  if (f.verdict !== "PASS" && f.verdict !== "FAIL") return null;
  const own = f.verdicts as { tolerance?: unknown } | undefined;
  if (f.aspect === "tolerance" || typeof own?.tolerance === "string") return "Checked with the stated tolerances.";
  return doc.verdict.tolerance == null ? "Checked as drawn, without tolerances." : "Checked as drawn. The tolerances are a check of their own.";
}

/** One correction that the checker suggests, and the pair that it is for. */
export interface Help {
  item: string | null;
  pair: string[] | null;
  /** the checker's words; null: it gives none for this pair */
  text: string | null;
  /** the amount in the text: enough for a PASS, or only what is missing ("minimum"); null: the text names no such amount (a shift that aligns holes), or says itself what comes on top of it (an overlap of unknown depth); "unknown": the record does not say how far the amount goes */
  amount: "pass" | "minimum" | "unknown" | null;
  /** another entry covers this one (the checker's own statement, never worked out here) */
  included: boolean;
  /** what happens between the two parts as long as nothing is changed for them */
  still: string | null;
}
const pairOf = (item: unknown): string[] | null => (typeof item === "string" && item.split(" | ").length === 2 ? item.split(" | ") : null);

/** What would help, for every pair that violates the requirement: the one on screen first, then the worst. A correction settles its own pair and no other;
 * a pair for which the checker gives none is named with what still happens to it. */
export function helps(f: Finding, m: Motion | null, name: Name, shown: readonly string[] | null = null): Help[] {
  const told: Omit<Help, "still">[] = f.changes?.length
    ? f.changes.map((c) => ({ item: c.item, pair: c.pair ?? pairOf(c.item), text: c.text, included: !!c.included_in, amount: !c.text ? null : enough(c) ? ("pass" as const) : f.kind === "pcb_mounting" || c.checker_mm === null ? null : typeof c.checker_mm === "number" ? ("minimum" as const) : ("unknown" as const) }))
    : f.change ? [{ item: (f.change.item as string | undefined) ?? null, pair: pairOf(f.change.item), text: f.change.text, included: false, amount: "unknown" as const }] : [];
  if (!told.some((t) => t.text)) return [];
  const bad = worstFirst(stretches(m, f).filter((x) => x.kind !== "open" && x.pair));
  const still = (pair: string[] | null) => {
    const s = pair && bad.find((x) => same(x.pair, pair));
    return s && m ? stretchText(m, s, name) : pair?.length === 2 && isGap(deciding(f)) ? `${name(pair[0])} is still too close to ${name(pair[1])}` : null;
  };
  // the four holes of a board can have one sentence between them: it is given once
  const out: Help[] = told.filter((t, i) => !t.text || told.findIndex((x) => x.text === t.text && (same(x.pair, t.pair) || (!x.pair && !t.pair))) === i).map((t) => ({ ...t, still: still(t.pair) }));
  for (const s of bad) if (!out.some((o) => same(o.pair, s.pair))) out.push({ item: null, pair: s.pair, text: null, included: false, amount: null, still: still(s.pair) });
  const rank = (h: Help) => { const i = bad.findIndex((x) => same(x.pair, h.pair)); return i < 0 ? bad.length : i; };
  return out.sort((a, b) => Number(same(b.pair, shown)) - Number(same(a.pair, shown)) || rank(a) - rank(b));
}

export { pairText };
