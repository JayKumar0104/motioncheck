/** Which parts a check held the moving ones against, and which it left out: from the record of the run, never from the list of parts that were there (package review of rc4, W1: a lift-off with
 * `exclude = ["beam"]` passed, and the report named the beam among the parts that it was checked against). Pure; tested in coverage.test.ts. */
import type { Coverage, Finding } from "../contract";

type Name = (key: string) => string;
const MOST = 8;
export const listed = (all: string[], most = MOST): string => {
  const some = all.slice(0, most), more = all.length - some.length;
  return more ? `${some.join(", ")} and ${more} more` : some.length > 1 ? `${some.slice(0, -1).join(", ")} and ${some[some.length - 1]}` : (some[0] ?? "");
};
const texts = (v: unknown): string[] | null => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : null);
/** A record that says what the check looked at. */
export type Known = Coverage & { against: string[] };
/** What is whole of it; anything else is not known. */
export function coverageOf(v: unknown): Known | null {
  const c = v as Coverage | null | undefined, against = texts(c?.against);
  if (!against) return null;
  const out = Array.isArray(c!.left_out) ? c!.left_out.filter((x) => typeof x?.solid === "string").map((x) => ({ solid: x.solid, why: typeof x.why === "string" ? x.why : "" })) : null;
  const others = typeof c!.others === "number" && Number.isInteger(c!.others) && c!.others > 0 ? c!.others : 0;
  return { against, left_out: out, ...(others ? { others } : {}) };
}
/** "tray, beam and 1 solid that the project does not name": what was left out, or null. */
function leftList(c: Coverage, name: Name): string | null {
  const named = (c.left_out ?? []).map((x) => name(x.solid)), n = c.others ?? 0, rest = n ? `${n} ${n > 1 ? "solids" : "solid"} that the project does not name` : null;
  if (!rest) return named.length ? listed(named) : null;
  return named.length ? `${named.length > MOST ? listed(named) : named.join(", ")} and ${rest}` : rest;
}
/** `all`: the whole lists, when a sentence had to cut one */
export interface Told { against: string; left: string | null; all?: { against: string[]; left: string[] } }
/** "Against lbase and lip." and "Not checked: beam, left out in the check." */
export function coverageText(v: unknown, name: Name): Told {
  const c = coverageOf(v);
  if (!c) return { against: "Which parts this check looked at is not recorded.", left: null };
  const against = c.against.length ? `Against ${listed(c.against.map(name))}.` : "Against no other part.";
  // no list of what else was there (a gap between named parts, a board on its mounts): the check speaks of its own parts alone
  if (!c.left_out && !c.others) return { against: `${against} Only these parts were looked at.`, left: null };
  const cut = c.against.length > MOST || (c.left_out?.length ?? 0) > MOST ? { all: { against: c.against.map(name), left: (c.left_out ?? []).map((x) => name(x.solid)) } } : {};
  const left = leftList(c, name);
  return { ...cut, against, left: left && `Not checked: ${left}, left out in the check.` };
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
  return said.length ? `Not checked: ${said.join("; ")}.` : null;
}
/** Two results of one check: did they look at the same parts? Only a difference, or something that both left out, is told. */
export function coverageCompared(before: unknown, after: unknown, name: Name): string | null {
  const [b, a] = [coverageOf(before), coverageOf(after)];
  if (!b && !a) return null;
  const key = (c: Known | null) => (c ? [[...c.against].sort().join("|"), (c.left_out ?? []).map((x) => x.solid).sort().join("|"), c.others ?? 0].join(" / ") : "");
  if (key(b) === key(a)) return coverageText(a, name).left?.replace(/^Not checked: (.*), left out in the check\.$/, "Not checked on either side: $1, left out in the check.") ?? null;
  const side = (c: Coverage | null) => { const t = coverageText(c, name); return [t.against, t.left].filter(Boolean).join(" "); };
  return `The two results did not look at the same parts. Before: ${side(b)} After: ${side(a)}`;
}
