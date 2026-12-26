/** Which parts a check held the moving ones against, and which it left out: from the record of the run, never from the list of parts that were there (package review of rc4, W1: a lift-off with
 * `exclude = ["beam"]` passed, and the report named the beam among the parts that it was checked against). Pure; tested in coverage.test.ts. */
import type { Coverage, Finding, Motion } from "../contract";

type Name = (key: string) => string;
const MOST = 8;
export const listed = (all: string[], most = MOST): string => {
  const some = all.slice(0, most), more = all.length - some.length;
  return more ? `${some.join(", ")} and ${more} more` : some.length > 1 ? `${some.slice(0, -1).join(", ")} and ${some[some.length - 1]}` : (some[0] ?? "");
};
const texts = (v: unknown): string[] | null => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : null);
/** A record that says what the check looked at. */
export type Known = Coverage & { against: string[] };
type Stop = NonNullable<Coverage["stops"]>[number];
const STOP = "the declared end stop", OPEN_STOP = `${STOP}: whether the part touches it at the end of the way is not decided or not recorded`;
const STATES: Record<string, string> = { touches: `${STOP}: the part touches it at the end of the way`, not_reached: `${STOP}: the part does not reach it`, early: `${STOP}: the part runs into it before the end of the way`, unknown: OPEN_STOP };
/** The declared end stops, with what was measured of each. The server's words count only beside a state that this page knows: an older server called every declared stop touched. */
export function stopsOf(v: unknown): Stop[] {
  const all = (v as Coverage | null | undefined)?.stops;
  return Array.isArray(all) ? all.filter((x) => typeof x?.solid === "string").map((x) => {
    const state = (typeof x.state === "string" && Object.hasOwn(STATES, x.state) ? x.state : "unknown") as NonNullable<Stop["state"]>;
    return { solid: x.solid, state, says: state !== "unknown" && typeof x.says === "string" && x.says ? x.says : STATES[state] };
  }) : [];
}

/** What lifts from a seat, slides on a guide or turns about a hinge touches it there, by declaration: no room is kept from it all the way. */
const SEATED = ["lift_off", "slide", "swing"];
/** Where a proven bound of this check holds, in the server's words; null: they name no exception, or there are none. */
export const provenWhere = (f: Pick<Finding, "margin"> | null | undefined): string | null => (typeof f?.margin?.proved_where === "string" && f.margin.proved_where ? f.margin.proved_where : null);
/** For how much of the way a PASS keeps its room, as far as the record says it: "all" only where it shows that nothing was excepted; "stop" only with a stop that was found touched; else the exception
 * in the server's words, or null: not said. */
export function kept(f: Finding, m: Motion | null | undefined): "all" | "stop" | { where: string } | null {
  const where = provenWhere(f), stops = stopsOf(f.coverage), rows = (m?.pairs ?? []).filter((r) => r.contact), apart = where ? { where } : null;
  if (SEATED.includes(f.kind) || rows.some((r) => r.contact !== "end_of_travel")) return apart;
  if (stops.length) return stops.every((x) => x.state === "touches") ? "stop" : null;
  if (apart || rows.length) return apart;
  // no stop is named: that there is none is known only from a record whose roles are whole
  return Array.isArray((f.coverage as Coverage | null | undefined)?.stops) || texts(f.coverage?.subject)?.length ? "all" : null;
}
/** How a bound is called that is proven of this check, with where it holds. */
export function provenText(f: Finding, m: Motion | null | undefined): string {
  const k = kept(f, m), where = provenWhere(f);
  return where ? `proven, ${where}` : k === "all" ? "proven everywhere on the way" : k === "stop" ? "proven up to the end stop" : "proven by the checker";
}
/** What is whole of it; anything else is not known. */
export function coverageOf(v: unknown): Known | null {
  const c = v as Coverage | null | undefined, against = texts(c?.against);
  if (!against) return null;
  const out = Array.isArray(c!.left_out) ? c!.left_out.filter((x) => typeof x?.solid === "string").map((x) => ({ solid: x.solid, why: typeof x.why === "string" ? x.why : "" })) : null;
  const others = typeof c!.others === "number" && Number.isInteger(c!.others) && c!.others > 0 ? c!.others : 0;
  const stops = stopsOf(v);
  return { against, left_out: out, ...(others ? { others } : {}), ...(stops.length ? { stops } : {}) };
}
/** "tray, beam and 1 solid that the project does not name": what was left out, or null. */
function leftList(c: Coverage, name: Name): string | null {
  const named = (c.left_out ?? []).map((x) => name(x.solid)), n = c.others ?? 0, rest = n ? `${n} ${n > 1 ? "solids" : "solid"} that the project does not name` : null;
  if (!rest) return named.length ? listed(named) : null;
  return named.length ? `${named.length > MOST ? listed(named) : named.join(", ")} and ${rest}` : rest;
}
/** `all`: the whole lists, when a sentence had to cut one */
export interface Told { against: string; left: string | null; stop?: string; all?: { against: string[]; left: string[] } }
/** "Against lbase and lip." and "Not checked: beam, left out in the check." */
export function coverageText(v: unknown, name: Name): Told {
  const c = coverageOf(v), stops = stopsOf(v), stop = stops.length ? { stop: stops.map((x) => `${name(x.solid)} is ${x.says.replace(/\.$/, "")}.`).join(" ") } : {};
  if (!c) return { against: "Which parts this check looked at is not recorded.", left: null, ...stop };
  const against = c.against.length ? `Against ${listed(c.against.map(name))}.` : "Against no other part.";
  // no list of what else was there (a gap between named parts, a board on its mounts): nobody can say what was left out
  if (!c.left_out && !c.others) return { against: `${against} Which other parts were there is not recorded.`, left: null, ...stop };
  const cut = c.against.length > MOST || (c.left_out?.length ?? 0) > MOST ? { all: { against: c.against.map(name), left: (c.left_out ?? []).map((x) => name(x.solid)) } } : {};
  const left = leftList(c, name);
  return { ...cut, ...stop, against, left: left && `Not checked: ${left}, left out in the check.` };
}
/** For the note under a result in which everything passed: each part that some check left out, with the checks. */
export function leftOutIn(findings: readonly Finding[], label: (f: Finding) => string, name: Name): string | null {
  const by = new Map<string, string[]>();
  for (const f of findings) for (const x of coverageOf(f.coverage)?.left_out ?? []) by.set(x.solid, [...(by.get(x.solid) ?? []), label(f)]);
  const unnamed = findings.flatMap((f) => { const n = coverageOf(f.coverage)?.others; return n ? [`${n} ${n > 1 ? "solids" : "solid"} that the project does not name in ${label(f)}`] : []; });
  // parts that the same checks left out are named together
  const groups = new Map<string, string[]>();
  for (const [solid, checks] of by) { const k = listed([...new Set(checks)]); groups.set(k, [...(groups.get(k) ?? []), name(solid)]); }
  const said = [...[...groups].map(([checks, solids]) => `${listed(solids)} in ${checks}`), ...unnamed];
  const open = [...new Set(findings.filter((f) => f.aspect !== "procedure" && !coverageOf(f.coverage)).map(label))];
  return [said.length ? `Not checked: ${said.join("; ")}.` : "", open.length ? `Which parts were looked at is not recorded for ${listed(open)}.` : ""].filter(Boolean).join(" ") || null;
}
/** Two results of one check: did they look at the same parts? Only a difference, or something that both left out, is told. */
export function coverageCompared(before: unknown, after: unknown, name: Name): string | null {
  const [b, a] = [coverageOf(before), coverageOf(after)];
  if (!b && !a) return null;
  const key = (c: Known | null) => (c ? [[...c.against].sort().join("|"), (c.left_out ?? []).map((x) => x.solid).sort().join("|"), c.others ?? 0, (c.stops ?? []).map((x) => `${x.solid} ${x.state}`).sort().join("|")].join(" / ") : "");
  if (key(b) === key(a)) return coverageText(a, name).left?.replace(/^Not checked: (.*), left out in the check\.$/, "Not checked on either side: $1, left out in the check.") ?? null;
  const side = (c: Coverage | null) => { const t = coverageText(c, name); return [t.against, t.stop, t.left].filter(Boolean).join(" "); };
  return `The two results did not look at the same parts. Before: ${side(b)} After: ${side(a)}`;
}
