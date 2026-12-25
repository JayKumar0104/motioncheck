/** What the page says about two results that were compared. It says it itself, from the two verdicts and the pairs of parts: a comparison file, and an old one all the
 * more, holds sentences that affirm a confirmed binding, a complete proof or a repair (audit of rc2, W1). None of them reaches the page: a comparison is reduced to
 * the fields listed here as it arrives, whoever sends it, and nothing else of it is kept. (Pure; compared.test.ts.) */
import type { ComparisonRow, ComparisonView, Statement } from "../contract";
import { coverageOf } from "./coverage";
import { whole } from "./statement";
import { fmtVerdict } from "../format";
import { recordedFix } from "./logic";

type Any = Record<string, unknown>;
const obj = (v: unknown): Any => (v && typeof v === "object" && !Array.isArray(v) ? (v as Any) : {});
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const flag = (v: unknown): boolean | null => (typeof v === "boolean" ? v : null);
const texts = (v: unknown): string[] => list(v).filter((x): x is string => typeof x === "string");
const only = (o: Any): Any => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined));
const xyz = (v: unknown): [number, number, number] | undefined => (Array.isArray(v) && v.length === 3 && v.every((x) => num(x) !== null) ? (v as [number, number, number]) : undefined);

/** Words that would affirm something about a comparison. A sentence of another origin that has one of them is not shown. */
const AFFIRMS = /confirm|proof|prove|verif|fix|repair|credit|bind|resolved|certif|guarant/i;
const plain = (v: unknown): string | undefined => { const s = str(v); return s && !AFFIRMS.test(s) ? s : undefined; };

const verdict = (v: unknown): string | null => str(v) ?? str(obj(v).overall) ?? null;
const sides = (v: unknown) => ({ before: verdict(obj(v).before), after: verdict(obj(v).after) });
const numbers = (v: unknown): Any | null => (v && typeof v === "object" ? only({ value_mm: num(obj(v).value_mm), margin_mm: num(obj(v).margin_mm), status: str(obj(v).status), overlap: flag(obj(v).overlap) }) : null);
const at = (v: unknown): Any | null => (v && typeof v === "object" ? only({ xyz_mm: xyz(obj(v).xyz_mm), at_stroke_mm: num(obj(v).at_stroke_mm) ?? undefined, at_deg: num(obj(v).at_deg) ?? undefined, at_t_mm: num(obj(v).at_t_mm) ?? undefined }) : null);
const ROLES = new Set(["failed_before", "fails_now", "limiting_before", "limiting_after"]);
/** What a comparison itself calls open about a check that passes now, by its code; the words are the page's. (That no proof was compared and no cause is known holds for every
 * one, and stands above the table.) */
const OPEN: Record<string, string> = {
  identity: "that parts of the same name are the same parts",
  reviewed_remap: "that these are the parts that were checked before",
  binding_changed: "that the later run looked at the parts that were meant",
  nominal_only: "that it holds with the tolerances",
  proof_incomplete: "that the later run looked at everything it had to",
};
const side = (v: unknown): Any => only({
  file: str(obj(v).file) ?? null, project: str(obj(v).project), verdict: verdict(obj(v).verdict),
  inputs: list(obj(v).inputs).map((i) => only({ role: str(obj(i).role), slot: num(obj(i).slot) ?? undefined, file: str(obj(i).file), sha256: str(obj(i).sha256) })),
});

/** The deciding statement of one side: its own quantity, limit and place, and no other word of the file (statement.ts). */
function told(v: unknown): Statement | null {
  if (!whole(v) || !plain(v.says) || (v.scenario && !plain(v.scenario))) return null;
  const { role, status, quantity, says, between, of, value, unit, limit, sense, difference, side: left, at: place } = v;
  return { row: "", role, status: str(status) ?? "", quantity, says, between: between ?? null, of: str(of) ?? null, value: value ?? null, unit, at_most: v.at_most === true, overlap: flag(v.overlap), overlap_mm: num(v.overlap_mm), limit: limit ?? null, sense, difference: difference ?? null,
    side: left === "missing" || left === "spare" ? left : null, difference_at_least: v.difference_at_least === true, at: place ? { param: str(place.param) ?? "", value: place.value, unit: place.unit === "deg" ? "deg" : "mm" } : null, point_mm: null, scenario: plain(v.scenario) ?? null };
}

/** The place of a row: of a board on its mounts that of the deciding hole of the side it belongs to; the comparison's own place can be another hole. */
function placed(r: Any): Any | null {
  const w = r.where ? obj(r.where) : null, s = obj(r.statements)[w?.side === "before" ? "before" : "after"];
  if (!w || !whole(s) || s.quantity === "gap") return w;
  return xyz(s.point_mm) ? { xyz_mm: s.point_mm, side: w.side } : null;
}

function row(v: unknown): ComparisonRow {
  const r = obj(v), m = obj(obj(r.margin).nominal), w = placed(r);
  return only({
    id: str(r.id) ?? "", kind: str(r.kind) ?? "", presence: str(r.presence) ?? "", json_path: str(r.json_path),
    overall: r.overall ? sides(r.overall) : undefined, nominal: r.nominal ? sides(r.nominal) : undefined,
    definition_changed: flag(r.definition_changed),
    counted: flag(obj(r.transition).counted) ?? flag(r.counted) ?? undefined,
    open: list(obj(r.transition).not_established ?? r.open).map((x) => str(obj(x).code) ?? str(x) ?? "").filter((k) => Object.keys(OPEN).includes(k)),
    margin_delta_mm: num(r.margin_delta_mm),
    statements: r.statements ? { before: told(obj(r.statements).before), after: told(obj(r.statements).after) } : undefined,
    margin: r.margin ? { nominal: { before: num(m.before), after: num(m.after), item_before: str(m.item_before) ?? null, item_after: str(m.item_after) ?? null } } : undefined,
    coverage: r.coverage ? { before: coverageOf(obj(r.coverage).before), after: coverageOf(obj(r.coverage).after) } : undefined,
    parts: texts(r.parts),
    where: w && xyz(w.xyz_mm) ? only({ ...at(w), side: w.side === "before" || w.side === "after" ? w.side : undefined, plane: plain(w.plane), json_path: str(w.json_path) }) : undefined,
    pairs: list(r.pairs).map((x) => {
      const p = obj(x);
      return { item: str(p.item) ?? "", pair: Array.isArray(p.pair) ? texts(p.pair) : null, requirement_mm: num(p.requirement_mm), requirement_before_mm: num(p.requirement_before_mm), requirement_after_mm: num(p.requirement_after_mm), before: numbers(p.before), after: numbers(p.after),
        at_before: at(p.at_before), at_after: at(p.at_after), roles: texts(p.roles).filter((k) => ROLES.has(k)) };
    }),
  }) as unknown as ComparisonRow;
}

/** Known to be of two different projects: by the comparison's word, or by their names. */
export const twoProjects = (c: Pick<ComparisonView, "before" | "after" | "same_project">): boolean => c.same_project === false || (!!c.before.project && !!c.after.project && c.before.project !== c.after.project);

/** The only way of a comparison into the page. */
export function plainComparison(raw: unknown): ComparisonView {
  const c = obj(raw), src = obj(c.binding_sources), before = side(c.before), after = side(c.after);
  const nodes = (v: unknown) => list(v).map((n) => only({ slot: num(obj(n).slot) ?? undefined, node_path: str(obj(n).node_path), selector: str(obj(n).selector), solids: num(obj(n).solids) ?? undefined }));
  return {
    before, after, same_project: flag(c.same_project), same_requirements: flag(c.same_requirements),
    rows: list(c.rows).map(row),
    // two projects have no parts in common that could have changed: what a comparison calls "added" there is another design
    parts: (twoProjects({ before, after, same_project: flag(c.same_project) }) ? [] : list(c.parts)).map((v) => {
      const p = obj(v);
      return only({
        alias: str(p.alias) ?? "", change: str(p.change) ?? "", moved_mm: xyz(p.moved_mm) ?? null, same_shape: flag(p.same_shape), same_place: flag(p.same_place), same_geometry: flag(p.same_geometry), what: plain(p.what),
        solids_before: texts(p.solids_before), solids_after: texts(p.solids_after), selectors_before: texts(p.selectors_before), selectors_after: texts(p.selectors_after),
        nodes_before: nodes(p.nodes_before), nodes_after: nodes(p.nodes_after),
      });
    }),
    unread: (["before", "after"] as const).filter((k) => c.binding_sources && str(obj(src[k]).status) !== "ok"),
  } as unknown as ComparisonView;
}

export interface Common {
  /** true: the two results can be held against each other; else nothing in it counts as resolved, and no difference is given */
  comparable: boolean;
  /** what has to be said before anything else, or null */
  first: string | null;
}
const nameOf = (s: { project?: string | null }) => s.project || null;

/** Do the two results speak about the same thing at all? What is not recorded counts as "no". */
export function common(c: ComparisonView): Common {
  const a = nameOf(c.before), b = nameOf(c.after), none = "Nothing here counts as resolved, and no differences are given.";
  if (twoProjects(c)) return { comparable: false, first: `These results are of two different projects${a && b && a !== b ? `, ${a} and ${b}` : ""}. ${none}` };
  if (c.same_project !== true) return { comparable: false, first: `It is not recorded whether both results are of the same project. ${none}` };
  const rows = c.rows, changed = rows.filter((r) => r.definition_changed === true || (r.presence !== "both" && r.presence !== "")), unknown = rows.filter((r) => r.definition_changed == null && r.presence === "both");
  if (rows.length && changed.length === rows.length) return { comparable: false, first: `The two results are about different requirements. ${none}` };
  if (rows.length && !changed.length && unknown.length === rows.length) return { comparable: false, first: `It is not recorded whether both results are about the same requirements. ${none}` };
  const short = (some: ComparisonRow[]) => some.map((r) => r.id.split("/").pop()).join(", ");
  const said = [changed.length ? `${short(changed)}: not the same requirement on both sides` : "", unknown.length ? `${short(unknown)}: it is not recorded whether the requirement is the same` : ""].filter(Boolean).join("; ");
  if (said) return { comparable: true, first: `${said}. What passes there now does not count as resolved.` };
  return c.same_requirements === false ? { comparable: true, first: "The requirements of the two results are not all the same. Only checks with the same requirement are held against each other." } : { comparable: true, first: null };
}

/** May the two sides of this one check be held against each other? */
export const sameCheckIn = (c: ComparisonView, r: ComparisonRow): boolean => common(c).comparable && r.presence === "both" && r.definition_changed === false && r.counted !== false;

/** the contents of the files of one side; null when one is not recorded */
const digests = (s: { inputs?: unknown[] }): string | null => {
  const all = (s.inputs ?? []).map((i) => (i as { sha256?: string }).sha256);
  return all.length && all.every(Boolean) ? all.sort().join() : null;
};
export const sidesOf = (r: ComparisonRow): { before: string | null; after: string | null } => {
  const v = r.overall?.before != null || r.overall?.after != null ? r.overall : r.nominal;
  return { before: v?.before ?? null, after: v?.after ?? null };
};

/** What the two verdicts of one check mean, in the page's own words. */
export function rowMeaning(c: ComparisonView, r: ComparisonRow): string {
  const { before: b, after: a } = sidesOf(r);
  if (r.presence === "added") return "Only the later result has this check.";
  if (r.presence === "removed") return "Only the earlier result has this check.";
  if (!common(c).comparable) return "Not known to be the same check: nothing follows from the two verdicts together.";
  if (r.definition_changed === true) return "The requirement is not the same on both sides: nothing follows from the two verdicts together.";
  if (r.definition_changed !== false) return "It is not recorded whether the requirement is the same: nothing follows from the two verdicts together.";
  if (!b || !a) return "One side has no verdict.";
  if (b === a) return "Same verdict before and after.";
  const same = digests(c.before) !== null && digests(c.before) === digests(c.after) ? " Both files have the same contents: the difference has another cause." : "";
  if (r.counted === false) return `${fmtVerdict(b)} before, ${fmtVerdict(a)} after, as recorded: it does not count as resolved.${same}`;
  if (b === "FAIL" && a === "PASS") return recordedFix + "." + same;
  if (b === "PASS" && a === "FAIL") return "Passed before and fails after the change." + same;
  return `${fmtVerdict(b)} before, ${fmtVerdict(a)} after, as recorded.${same}`;
}

/** What the comparison leaves open about a check that passes now, or null. It stands below the pairs: the verdicts and gaps are what one wants to see first. */
export function rowOpen(c: ComparisonView, r: ComparisonRow): string | null {
  const { before, after } = sidesOf(r), open = Array.isArray(r.open) ? (r.open as string[]) : [];
  return r.presence === "both" && common(c).comparable && after === "PASS" && before !== after && open.length ? `Not established: ${open.map((k) => OPEN[k]).join("; ")}.` : null;
}

/** The two verdicts in one line. "Then" only where the second is the answer to the first. */
export function bothVerdicts(c: ComparisonView): string {
  return common(c).comparable ? "then" : "and";
}
