/**
 * Pure helpers over the contract types (no React, no store). Lane U. Tested in logic.test.ts.
 * Nothing here decides a verdict: verdict strings are passed through from the EvidenceDoc.
 */
import type {
  ComparisonView,
  EvidenceDoc,
  Finding,
  Highlight,
  HighlightRole,
  Located,
  Marker,
  Mat4,
  ModelInfo,
  Motion,
  PoseMark,
  SceneState,
  TreeNode,
  Verdict,
  Vec3,
} from "../contract";
import { scenePoses } from "../poses";
import { color } from "../theme";
import { fmtLowerMm, fmtParam, solidShort } from "../format";
import { findingCategory, type FindingCategory } from "./findingCategory";
import { answers, cardOf, deciding, inView, isGap, leftText, samePair, statementsOf } from "../workflow/statement";

export const VERDICT_ORDER: Verdict[] = ["FAIL", "ERROR", "INCONCLUSIVE", "NOT_RUN", "PASS"];

export function verdictRank(v: string): number {
  const i = VERDICT_ORDER.indexOf(v as Verdict);
  return i < 0 ? VERDICT_ORDER.length : i;
}

export function countByVerdict(findings: Finding[]): Record<Verdict, number> {
  const out: Record<Verdict, number> = { PASS: 0, FAIL: 0, INCONCLUSIVE: 0, ERROR: 0, NOT_RUN: 0 };
  for (const f of findings) {
    const k = (f.verdict in out ? f.verdict : "NOT_RUN") as Verdict;
    out[k]++;
  }
  return out;
}

export interface FindingFilter {
  verdicts: Verdict[]; // empty = all
  query: string;
  /** phase 13 (F1): empty = all categories */
  categories?: FindingCategory[];
}

export function findingMatches(f: Finding, q: string): boolean {
  if (!q) return true;
  const hay = [
    f.id,
    f.requirement_id,
    f.procedure ?? "",
    f.operation ?? "",
    f.kind,
    f.headline,
    f.aspect,
    ...f.reasons.map((r) => r.code),
    ...f.parts,
  ]
    .join(" ")
    .toLowerCase();
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .every((t) => hay.includes(t));
}

export function filterFindings(findings: Finding[], filter: FindingFilter): Finding[] {
  const cats = filter.categories ?? [];
  return findings.filter(
    (f) =>
      (filter.verdicts.length === 0 || filter.verdicts.includes(f.verdict)) &&
      (cats.length === 0 || cats.includes(findingCategory(f))) &&
      findingMatches(f, filter.query.trim()),
  );
}

export interface FindingGroup {
  key: string;
  kind: "procedure" | "requirements";
  label: string;
  /** The procedure-level finding (aspect "procedure"), when the doc has one. */
  head: Finding | null;
  items: { finding: Finding; depth: number }[];
}

/**
 * Group findings: procedures first (in document order), each with its procedure-level finding as the head and its
 * operations below; then stand-alone requirements (findings without a procedure), in document order.
 */
export function groupFindings(findings: Finding[]): FindingGroup[] {
  const procs = new Map<string, FindingGroup>();
  const reqs: FindingGroup = {
    key: "__requirements",
    kind: "requirements",
    label: "Requirements",
    head: null,
    items: [],
  };
  for (const f of findings) {
    if (f.procedure) {
      let g = procs.get(f.procedure);
      if (!g) {
        g = { key: "proc:" + f.procedure, kind: "procedure", label: f.procedure, head: null, items: [] };
        procs.set(f.procedure, g);
      }
      if (f.aspect === "procedure" && !f.operation && !g.head) g.head = f;
      else g.items.push({ finding: f, depth: f.operation ? 1 : 0 });
    } else {
      reqs.items.push({ finding: f, depth: 0 });
    }
  }
  const out = [...procs.values()];
  if (reqs.items.length) out.push(reqs);
  return out;
}

/** Flat order of findings as the grouped list shows them (for keyboard up/down). */
/** The checks among the findings. The head of a sequence repeats what its steps say, so it is no check of its own and is not counted; a sequence without
 * steps in the result stands for itself. */
export function checksOnly(findings: Finding[]): Finding[] {
  const steps = new Set(findings.filter((f) => f.operation).map((f) => f.procedure));
  return oneVerdict(findings).filter((f) => !isSetup(f) && !(f.aspect === "procedure" && !f.operation && steps.has(f.procedure)));
}
/** It stands for a result that holds no check at all, and is none. */
export const isSetup = (f: Pick<Finding, "kind">): boolean => f.kind === "project_setup";
/** A step that its procedure does not require decides nothing. A record without `effective_required` has only what was declared of the step. */
export const isOptional = (f: Pick<Finding, "effective_required" | "required">): boolean => f.effective_required === false || (f.effective_required == null && f.required === false);
/** What may be said of all checks of a result together. `passed`: every required one passed, and so did the whole. */
export interface Tally { asked: Finding[]; more: Finding[]; bad: number; passed: boolean; head: string | null; beside: string | null }
export function tally(checks: Finding[], overall: unknown): Tally {
  const asked = checks.filter((f) => !isOptional(f)), more = checks.filter(isOptional), n = asked.length, bad = asked.filter((f) => f.verdict !== "PASS").length, lost = more.filter((f) => f.verdict !== "PASS").length;
  const passed = n > 0 && !bad && (overall == null || overall === "PASS");
  const head = !checks.length ? null : !n ? "No check of this result is required" : bad ? (n === 1 ? "The check did not pass" : `${bad} of ${n} checks did not pass`)
    : passed ? (n === 1 ? "The check passed" : `All ${n} checks passed`) : `${n === 1 ? "The check passed by itself" : `Each of the ${n} checks passed by itself`}, but the result as a whole did not`;
  const one = more.length === 1, beside = more.length ? `${more.length}${n ? " more" : ""} ${one ? "is" : "are"} not required and ${one ? "decides" : "decide"} nothing${lost ? `; ${one ? "it" : lost} did not pass` : ""}.` : null;
  return { asked, more, bad, passed, head, beside };
}
/** One half of a check that is asked for with tolerances: how it stands as drawn, and with them. */
export interface Half { text: string; verdict: string; finding: Finding }
/** The words PASS and FAIL belong to the check as it is stated, and to nothing else (lead's decision after test set C): a half of it has neither, nor a colour or a tick. */
export const halfWords = (verdict: string): string => (verdict === "PASS" ? "meets the limit" : verdict === "FAIL" ? "does not meet the limit" : "not settled");
/** The two halves of the check that this finding belongs to: "as drawn: meets the limit"; none for a check without tolerances. */
export function halvesOf(findings: readonly Finding[], f: Finding): Half[] {
  const own = findings.filter((x) => x.requirement_id === f.requirement_id && x.procedure === f.procedure && x.aspect !== "procedure"), tol = own.find((x) => x.aspect === "tolerance"), drawn = own.find((x) => x.aspect !== "tolerance");
  if (f.aspect === "procedure" || !tol || !drawn) return [];
  const plain = drawn.aspect === "nominal" ? drawn.verdict : (drawn.verdicts as { nominal?: unknown } | undefined)?.nominal;
  const half = (name: string, verdict: string, finding: Finding): Half => ({ text: `${name}: ${halfWords(verdict)}`, verdict, finding });
  return [...(typeof plain === "string" ? [half("as drawn", plain, drawn.aspect === "nominal" ? drawn : drawnHalf(drawn, plain))] : []), half("with tolerances", tol.verdict, tol)];
}
/** A step has one finding for both halves. Its drawn half is an entry of its own: its own rows, no tolerance case, no advice for one. Made once for each finding, so that it stays the same object. */
const DRAWN = new WeakMap<Finding, Finding>(), HALF = "#as-drawn";
function drawnHalf(f: Finding, verdict: string): Finding {
  const rows = statementsOf(f).filter((s) => !s.scenario), lead = rows.find((s) => s.role !== "first" && s.status === verdict) ?? rows.find((s) => s.role !== "first");
  const own = DRAWN.get(f) ?? { ...f, id: f.id + HALF, aspect: "nominal", verdict: verdict as Verdict, verdicts: undefined, reasons: [], changes: undefined, change: undefined, next_steps: undefined,
    statements: lead ? [{ ...lead, role: "deciding" as const }, ...rows.filter((s) => s !== lead)] : [] };
  DRAWN.set(f, own);
  return own;
}
/** A finding by its id, also the drawn half of a step. */
export function findingOf(findings: readonly Finding[] | undefined, id: string | null | undefined): Finding | null {
  if (!id) return null;
  const f = findings?.find((x) => x.id === (id.endsWith(HALF) ? id.slice(0, -HALF.length) : id)) ?? null;
  return f && id.endsWith(HALF) ? (halvesOf(findings!, f).find((h) => h.finding.id === id)?.finding ?? null) : f;
}
/** Is the check of this finding asked for with tolerances? Then every number of the plot is of the parts as drawn, and says so. */
export const hasHalves = (findings: readonly Finding[] | undefined, f: Finding | null): boolean => !!f && !!findings && halvesOf(findings, f).length > 0;
/** The finding that stands for the check as it is stated: a step has the verdict of both halves itself; of a requirement it is the half that did not pass, else the one with the tolerances. */
export function statedFinding(findings: readonly Finding[], f: Finding): Finding {
  const halves = halvesOf(findings, f);
  if (!halves.length) return f;
  const step = findings.find((x) => x.aspect === "operation" && x.requirement_id === f.requirement_id && x.procedure === f.procedure);
  if (step) return step;
  const [drawn, tol] = halves.map((h) => h.finding);
  return !tol ? drawn : drawn.verdict !== "PASS" && verdictRank(drawn.verdict) <= verdictRank(tol.verdict) ? drawn : tol;
}
/** Every check once, with the verdict that it has as stated. */
export const oneVerdict = (findings: Finding[]): Finding[] => findings.filter((f) => statedFinding(findings, f) === f);
/** The checks in the order in which they are gone through: what did not pass first. */
export const checkOrder = (findings: Finding[]): Finding[] =>
  flatFindingOrder(groupFindings(checksOnly(findings))).map((f, i) => ({ f, i })).sort((a, b) => Number(isOptional(a.f)) - Number(isOptional(b.f)) || verdictRank(a.f.verdict) - verdictRank(b.f.verdict) || a.i - b.i).map((x) => x.f);

export function flatFindingOrder(groups: FindingGroup[]): Finding[] {
  const out: Finding[] = [];
  for (const g of groups) {
    if (g.head) out.push(g.head);
    for (const it of g.items) out.push(it.finding);
  }
  return out;
}

/**
 * Short display label for a finding id ("operation:svc/swing" → "swing", "requirement:gap:nominal" → "gap",
 * "procedure:svc" → "svc", "project:setup" → "project setup"). The full id stays available in tooltips.
 */
export function findingLabel(f: Pick<Finding, "id" | "operation" | "procedure" | "aspect">): string {
  if (f.operation) return f.operation;
  if (f.id === "project:setup") return "project setup";
  const m = /^(operation|procedure|requirement|rule|project):(.*)$/.exec(f.id);
  let rest = m ? m[2] : f.id;
  if (m && m[1] === "requirement") rest = rest.replace(/:(nominal|tolerance|overall)$/, "");
  return rest || f.id;
}

/**
 * Names of solids on screen. A CAD label is used only while one solid of the model carries it; two solids with one label
 * are told apart by their path, and by their input file when the paths repeat too. Without a model (or for a name the
 * result could not tie to one solid) the key itself is shown, shortened.
 */
export function solidNamer(
  solids: { key: string; label: string; path?: string }[] | null | undefined,
): (key: string) => string {
  const count = (xs: string[]) => {
    const n = new Map<string, number>();
    for (const x of xs) n.set(x, (n.get(x) ?? 0) + 1);
    return n;
  };
  const list = solids ?? [];
  const pathOf = (x: { key: string; path?: string }) => x.path || x.key.replace(/^@[^:]*:/, "");
  const labels = count(list.map((x) => x.label));
  const paths = count(list.map(pathOf));
  const names = new Map(
    list.map((x) => [
      x.key,
      x.label && labels.get(x.label) === 1
        ? x.label
        : paths.get(pathOf(x)) === 1
          ? pathOf(x)
          : x.key.replace(/^@/, ""),
    ]),
  );
  return (key) => names.get(key) ?? (key.startsWith("@env:") ? `${key.slice(5)} (envelope)` : solidShort(key));
}

// ------------------------------------------------------------------------------------------------ docs and models

function filesOf(inputs: unknown): string[] {
  if (!Array.isArray(inputs)) return [];
  const rows = inputs
    .map((x, i) => {
      const o = (x ?? {}) as { slot?: number; file?: string; path?: string; after_file?: string };
      return { slot: typeof o.slot === "number" ? o.slot : i + 1, file: o.file ?? o.path ?? null };
    })
    .filter((r): r is { slot: number; file: string } => typeof r.file === "string" && r.file.length > 0);
  rows.sort((a, b) => a.slot - b.slot);
  return rows.map((r) => r.file);
}

/** The solids a result names itself, so that two with one name are told apart while its geometry is not loaded. */
export function docSolids(doc: EvidenceDoc | null): { key: string; label: string }[] {
  const keys = new Set<string>();
  for (const m of doc?.motions ?? [])
    for (const k of [...m.moving, ...(m.pairs ?? []).flatMap((r) => r.pair), ...m.tracks.sampled.flatMap((s) => s.pair ?? [])]) keys.add(k);
  for (const f of doc?.findings ?? []) for (const k of [...(f.parts ?? []), ...(f.margin?.pair ?? [])]) keys.add(k);
  return [...keys].filter((k) => /^@\d+:/.test(k)).map((key) => ({ key, label: key.replace(/^@\d+:/, "") }));
}

/** STEP files to show for a doc: the "after" inputs of a comparison, else the doc's own inputs, by slot. */
export function docModelFiles(doc: EvidenceDoc): string[] {
  if (doc.comparison) {
    const after = filesOf(doc.comparison.after?.inputs);
    if (after.length) return after;
  }
  return filesOf(doc.inputs);
}

/** The files that a result is about, by name: a verdict stands under this name, not under the project's, which is often called after its first file. */
export const designName = (doc: Pick<EvidenceDoc, "inputs" | "source">): string =>
  (doc.inputs ?? []).map((i) => (i.file ?? "").split("/").pop()).filter(Boolean).join(" + ") || (doc.source.path.split("/").pop() ?? "");

export function comparisonFiles(cmp: ComparisonView, side: "before" | "after"): string[] {
  return filesOf(cmp[side]?.inputs);
}

export function filesKey(files: string[]): string {
  return files.join("\n");
}

export function sameFiles(a: string[] | null | undefined, b: string[] | null | undefined): boolean {
  if (!a || !b) return false;
  return filesKey(a) === filesKey(b);
}

/**
 * Does the loaded model correspond to the doc's inputs? Compared by sha256 per slot where both are known, else by path.
 * Returns null when there is nothing to compare.
 */
export function modelMatchesDoc(model: ModelInfo | null, doc: EvidenceDoc | null): boolean | null {
  if (!model || !doc) return null;
  const inputs = [...doc.inputs].sort((a, b) => a.slot - b.slot);
  if (!inputs.length) return null;
  if (doc.comparison) return null; // comparison docs carry two revisions; the revision toggle decides
  for (const inp of inputs) {
    const f = model.files.find((x) => x.slot === inp.slot);
    if (!f) return false;
    if (inp.sha256 && f.sha256) {
      if (inp.sha256 !== f.sha256) return false;
    } else if (inp.file !== f.path) return false;
  }
  return true;
}

// ------------------------------------------------------------------------------------------------ scene state

export function motionForFinding(doc: EvidenceDoc, f: Finding): Motion | null {
  if (f.motion_id) {
    const m = doc.motions.find((x) => x.id === f.motion_id);
    if (m) return m;
  }
  return doc.motions.find((m) => m.finding_id === f.id) ?? null;
}

/** Solids hidden by an evaluation state: removed ones, and (when `present` is a list) every solid not present. */
export function sceneHidden(scene: SceneState | null, allKeys: string[]): Set<string> {
  const out = new Set<string>();
  if (!scene) return out;
  for (const k of scene.removed ?? []) out.add(k);
  if (Array.isArray(scene.present)) {
    const present = new Set(scene.present);
    for (const k of allKeys) if (!present.has(k)) out.add(k);
  }
  return out;
}

/** Poses for the current view: the motion's scene at `value`, or just the state's posed solids. */
export function currentPoses(
  motion: Motion | null,
  value: number | null,
  scene: SceneState | null,
): Record<string, Mat4> {
  if (motion) return scenePoses(motion, value);
  const out: Record<string, Mat4> = {};
  for (const p of scene?.posed ?? []) for (const k of p.solids) out[k] = p.mat4;
  return out;
}

// ------------------------------------------------------------------------------------------------ recorded events

/** The recorded events of a motion that a pose, a pair, a marker or a measurement can belong to (contract P6). */
export type EventKind = "first" | "limiting" | "worst" | "scenario";

export interface EventView {
  kind: EventKind;
  mark: PoseMark;
  /** (moving, obstacle) of this event. */
  pair: string[];
  /** true: the pose on screen is this event's pose; false: it is the nearest recorded event. */
  exact: boolean;
}

export const EVENT_LABEL: Record<EventKind, string> = {
  first: "first failure",
  limiting: "limiting case",
  worst: "worst evaluated pose",
  scenario: "worst tolerance case",
};

const clampTo = (m: Motion, v: number) => (m.param ? Math.min(m.param.max, Math.max(m.param.min, v)) : v);

/** The events of a finding on its motion, in the order that breaks ties: a tolerance finding's own case comes first. */
const CASES = new WeakMap<object, PoseMark>();
/** A step that only its tolerances break has the place of the case, but not every server gives it the position on the way there. The step's own tolerance half has it: the same case, the same two parts. */
export function withCasePlaces<T extends { findings?: Finding[] }>(doc: T): T {
  for (const f of doc.findings ?? []) {
    const own = f.where;
    if (f.aspect === "tolerance" || !own?.scenario || own.value !== undefined || !deciding(f)?.scenario) continue;
    const text = (s: unknown) => (typeof s === "string" ? s : (s as { text?: string } | null)?.text);
    const half = doc.findings!.find((g) => g.aspect === "tolerance" && g.requirement_id === f.requirement_id && g.where?.value !== undefined && text(g.where.scenario) === text(own.scenario) && g.where.pair?.join("|") === own.pair?.join("|"));
    if (half) f.where = half.where;
  }
  return doc;
}
export function motionEvents(f: Finding | null, m: Motion | null): Omit<EventView, "exact">[] {
  if (!m) return [];
  const out: Omit<EventView, "exact">[] = [];
  const add = (kind: EventKind, mark: PoseMark | undefined) => {
    if (mark && Number.isFinite(mark.value) && (mark.pair?.length ?? 0) >= 2) out.push({ kind, mark, pair: mark.pair! });
  };
  // the case that decides is the place of a step that only its tolerances break, too: it opened at another pair, that passes (browser review of rc4, N3)
  const w = f?.aspect === "tolerance" || deciding(f)?.scenario ? f!.where : undefined;
  if (w?.scenario && w.value !== undefined) {
    // one place, one object: a view that compares what it is given would else draw itself without end (test set C, 18: React error #185 in the inspector)
    const mark = CASES.get(w) ?? { value: w.value, pair: w.pair, near: w, scenario: w.scenario, json_path: w.json_path };
    CASES.set(w, mark);
    add("scenario", mark);
  }
  add("first", m.first_failure);
  add("limiting", m.limiting);
  // usually the limiting record's own pose; a separate event only when the document marks another pose or pair
  if (!sameMark(m.worst, m.limiting)) add("worst", m.worst);
  return out;
}

const sameMark = (a: PoseMark | undefined, b: PoseMark | undefined) =>
  !!a && !!b && a.value === b.value && (a.pair ?? []).join("|") === (b.pair ?? []).join("|");

/** The event the "Worst" command shows. */
export const worstEvent = (m: Motion): EventKind => (sameMark(m.worst, m.limiting) ? "limiting" : "worst");

/**
 * The recorded event on screen: the one that was picked while the pose is still its pose, else the event at exactly this
 * pose, else the nearest one (ties and no pose: in order). Highlights, counterpart, marker, measurement and labels all
 * come from this one answer, so they can never name different pairs.
 */
export function eventInView(
  f: Finding | null,
  m: Motion | null,
  value?: number | null,
  picked?: EventKind | null,
): EventView | null {
  const events = motionEvents(f, m);
  if (!m || !events.length) return null;
  if (value == null || !Number.isFinite(value)) return { ...events[0], exact: false };
  const at = (e: { mark: PoseMark }) => Math.abs(clampTo(m, e.mark.value) - value);
  const own = events.find((e) => e.kind === picked && at(e) <= 1e-9);
  if (own) return { ...own, exact: true };
  const near = [...events].sort((a, b) => at(a) - at(b))[0];
  return { ...near, exact: at(near) <= 1e-9 };
}

/** Changes exactly when highlights, markers or labels of the event in view must change. */
export const eventKey = (v: EventView | null): string => (v ? `${v.kind}:${v.exact}:${v.mark.value}` : "");

/** The recorded place at which the deciding row stands: there a finding opens (rc4). None when the row is an upper bound, or stands at no position of the way (a tolerance case, a plug's room). */
export function homeEvent(f: Finding | null, m: Motion | null): Omit<EventView, "exact"> | null {
  const s = deciding(f);
  if (!s || s.at_most) return null;
  const all = motionEvents(f, m).map((e) => ({ e, row: inView(f, { ...e, exact: true }) }));
  // the row of an overlap can be the one of its depth, which has no station; the first contact of the same two parts is then the place of it
  return (all.find((x) => x.row === s) ?? all.find((x) => s.overlap && x.row?.overlap && samePair(x.row.between, s.between)))?.e ?? null;
}

/** Where to put the playhead when a motion is opened. Phase 19: a failed one at its worst place, when the result has measured the gap there. The first
 * violation is always just below the limit ("0.005 mm missing") and looks like a trifle, whatever comes after it. Otherwise: the first event, else the start. */
export function initialMotionValue(m: Motion, f: Finding | null = null): number {
  const home = homeEvent(f, m);
  if (home && m.curve?.established !== false) return clampTo(m, home.mark.value);
  const worst = m.first_failure ? motionEvents(f, m).find((e) => e.kind !== "first" && typeof (e.mark.distance_mm ?? e.mark.worst_observed_mm) === "number") : null;
  if (worst && !worst.mark.upper_bound && m.curve?.established !== false) return clampTo(m, worst.mark.value);
  const first = motionEvents(f, m)[0]?.mark ?? [m.first_failure, m.worst].find((x) => x && Number.isFinite(x.value));
  return first ? clampTo(m, first.value) : m.param.min;
}

/**
 * The other side of a pair: of the event in view when a pose is given, else of the first failure, the limiting pair, the
 * worst pair or the finding's parts, minus the moving solids. Keys not in `solidKeys` (e.g. a declared tool envelope) are
 * dropped; an event's pair is never replaced by another event's.
 */
export function pairCounterpart(
  f: Finding | null,
  m: Motion | null,
  solidKeys: Set<string> | null,
  value?: number | null,
  picked?: EventKind | null,
): string[] {
  const moving = new Set(m?.moving ?? []);
  const view = value == null ? null : eventInView(f, m, value, picked);
  const cands: (string[] | undefined)[] = view
    ? [view.pair]
    : [m?.first_failure?.pair, m?.limiting?.pair, m?.worst?.pair, f?.parts];
  for (const c of cands) {
    const ks = (c ?? []).filter((k) => !moving.has(k) && (!solidKeys || solidKeys.has(k)));
    if (ks.length) return [...new Set(ks)];
  }
  return [];
}

/** Datum faces define the motion's axis or target; they are never a failing or limiting face. */
const isDatumFace = (fr: { label?: string }) => /^datum /.test(fr.label ?? "");

/**
 * Viewer highlights for a finding. With an event in view: its moving solid "moving" (the other members that move with it
 * in a quieter blue), its other solid "obstacle" ("base" on a PASS), its own faces "fail" (first violation) or "limiting",
 * and every other solid the finding names "base". Without one: moving solids "moving"; a solid whose face the JSON names
 * takes that face's role; the other parts are the counterpart. Faces are "fail" on a FAIL, "inconclusive" on an
 * INCONCLUSIVE, else "limiting". Datum faces keep the colour of the motion axis.
 */
export function findingHighlights(
  f: Finding,
  motion: Motion | null,
  solidKeys: Set<string> | null,
  view: EventView | null = null,
): Highlight[] {
  if (view && motion) return eventHighlights(f, motion, solidKeys, view);
  const out: Highlight[] = [];
  const has = (k: string) => !solidKeys || solidKeys.has(k);
  const roleOf = new Map<string, HighlightRole>();
  for (const k of motion?.moving ?? []) roleOf.set(k, "moving");
  // a gap at rest: what is checked and what it keeps clear of are two colours, not one
  const rest = motion ? null : deciding(f)?.between;
  if (rest?.length === 2 && rest[0] !== rest[1]) roleOf.set(rest[0], "moving").set(rest[1], "obstacle");
  for (const fr of f.faces ?? []) {
    if (roleOf.has(fr.solid)) continue;
    if (fr.role === "moving" || fr.role === "base" || fr.role === "obstacle") roleOf.set(fr.solid, fr.role);
  }
  const counterpartRole: HighlightRole =
    f.verdict === "FAIL" || f.verdict === "INCONCLUSIVE" || f.verdict === "ERROR" ? "obstacle" : "base";
  for (const k of [...(f.parts ?? []), ...pairCounterpart(f, motion, null)])
    if (!roleOf.has(k)) roleOf.set(k, counterpartRole);
  for (const [k, role] of roleOf) if (has(k)) out.push({ solid: k, role });
  const faceRole: HighlightRole =
    f.verdict === "FAIL" ? "fail" : f.verdict === "INCONCLUSIVE" ? "inconclusive" : "limiting";
  for (const fr of f.faces ?? []) {
    if (has(fr.solid) && Number.isInteger(fr.face_index) && fr.face_index > 0)
      out.push(
        isDatumFace(fr)
          ? { solid: fr.solid, face_index: fr.face_index, role: "base", color: color.visual }
          : { solid: fr.solid, face_index: fr.face_index, role: faceRole },
      );
  }
  return out;
}

function eventHighlights(
  f: Finding,
  motion: Motion,
  solidKeys: Set<string> | null,
  view: EventView,
): Highlight[] {
  const out: Highlight[] = [];
  const has = (k: string) => !solidKeys || solidKeys.has(k);
  const [mover, other] = view.pair;
  const blocked = f.verdict === "FAIL" || f.verdict === "INCONCLUSIVE" || f.verdict === "ERROR";
  const role = new Map<string, Highlight>();
  for (const k of motion.moving)
    role.set(k, k === mover ? { solid: k, role: "moving" } : { solid: k, role: "moving", color: color.movingOther });
  if (!role.has(mover)) role.set(mover, { solid: mover, role: "moving" });
  if (!role.has(other)) role.set(other, { solid: other, role: blocked ? "obstacle" : "base" });
  for (const k of f.parts ?? []) if (!role.has(k)) role.set(k, { solid: k, role: "base" });
  for (const h of role.values()) if (has(h.solid)) out.push(h);
  const faces = Array.isArray(view.mark.faces) ? view.mark.faces : [];
  for (const fr of faces)
    if (has(fr.solid) && fr.face_index > 0)
      out.push({ solid: fr.solid, face_index: fr.face_index, role: view.kind === "first" ? "fail" : "limiting" });
  for (const fr of f.faces ?? [])
    if (isDatumFace(fr) && has(fr.solid) && fr.face_index > 0)
      out.push({ solid: fr.solid, face_index: fr.face_index, role: "base", color: color.visual });
  return out;
}

/** "shield_can / latch_boss" */
/** Is the margin itself a proven bound? (Every pair was left out, nothing was measured; and the file and the second run vouch for it.) */
export const marginIsBound = (m: Finding["margin"]): boolean => m?.kind === "at_least" && m.proved_mm != null && !m.searched;

/** The margin of a finding in one line: "+0.312358 mm", or "≥ +1.924950 mm" when it is a bound. */
export function marginText(f: Pick<Finding, "verdict" | "margin" | "statements"> | null | undefined): string | null {
  if (f && !answers(f as Finding)) {
    const c = cardOf(deciding(f as Finding), false);
    return c ? `${c.actual}, no answer` : null;
  }
  const told = leftText(deciding(f as Finding));
  if (told !== null) return told;
  // every pair was left out because their boxes are far apart: there is no row to tell of, and the margin block is one bound for all of them
  const m = f?.margin;
  return m?.margin_mm != null && marginIsBound(m) ? `≥ ${fmtLowerMm(m.margin_mm, { signed: true })}` : null;
}

export function pairText(pair: readonly string[] | null | undefined, name: (k: string) => string = solidShort): string {
  return pair?.length ? pair.map(name).join(" / ") : "pair not stated";
}

/** "limiting case · plate / base (nominal geometry)": an event with its pair, and its scenario or scope. */
export function eventText(v: EventView, name: (k: string) => string = solidShort): string {
  const of = v.mark.scenario?.text ?? v.mark.scope;
  return `${EVENT_LABEL[v.kind]} · ${pairText(v.pair, name)}${of ? ` (${of})` : ""}`;
}

const POSE_OF: Record<string, string> = {
  first_failure: "first failure",
  first_blocked: "first blocked",
  first_unresolved: "first unresolved",
  first_unproved: "first unproved",
  limiting: "closest pose",
};

/**
 * Whose pose a finding's recorded pose is: the event and its pair. It need not be the event in view, nor the limiting pair
 * named beside it.
 */
export function poseOwner(f: Finding, m: Motion | null, name: (k: string) => string = solidShort): { event: string; pair: string | null } {
  const kind = f.at?.kind ?? "";
  const pair = kind === "limiting" ? m?.limiting?.pair : f.aspect === "procedure" ? f.margin?.pair : kind === "first_failure" ? m?.first_failure?.pair : undefined;
  return { event: POSE_OF[kind] ?? "recorded pose", pair: pair?.length ? pairText(pair, name) : null };
}

/** A recorded location in words: its pair, the pose it was recorded at, and its scenario. */
export function locationText(
  w: { pair?: string[]; value?: number; scenario?: { text: string } } | null | undefined,
  m: Motion | null,
  name: (k: string) => string = solidShort,
): string {
  if (!w) return "";
  return [
    w.pair?.length ? pairText(w.pair, name) : "",
    m && w.value !== undefined ? `at ${m.param.name} = ${fmtParam(w.value, m.param.unit)}` : "",
    w.scenario ? `(${w.scenario.text})` : "",
  ]
    .filter(Boolean)
    .join(" ");
}

/** A comparison row's location in words: which of the two results recorded it, and at which pose of that result's motion. */
export function compareLocation(id: string, w: Located): string {
  const poses: [number | undefined, string, "mm" | "deg"][] = [
    [w.at_stroke_mm, "s", "mm"],
    [w.at_s_mm, "s", "mm"],
    [w.at_t_mm, "t", "mm"],
    [w.at_deg, "theta", "deg"],
  ];
  const at = poses.find((p) => typeof p[0] === "number");
  return [id, w.side ? `${w.side} result` : "", at ? `at ${at[1]} = ${fmtParam(at[0]!, at[2])}` : ""].filter(Boolean).join(" · ");
}

/**
 * Markers of a finding. At an event's own pose: that event's recorded location, named with its pair. At any other pose:
 * the finding's location, named with the pair and the pose it was recorded at, so it is never read as the pose on screen.
 */
export function findingMarkers(
  f: Finding,
  motion: Motion | null = null,
  view: EventView | null = null,
  name: (k: string) => string = solidShort,
): Marker[] {
  const own = view?.exact ? view.mark.near : undefined;
  if (view && own?.xyz_mm)
    return [
      {
        id: `event:${view.kind}:${f.id}`,
        xyz_mm: own.xyz_mm,
        kind: view.kind === "first" ? "failure" : "limiting",
        label: eventText(view, name),
      },
    ];
  // at rest: the place of the deciding row, with its number when it is not the gap that the view measures; a result without rows has a place and no number
  const row = motion ? null : deciding(f), card = cardOf(row, answers(f));
  const spot = row?.point_mm;
  if (row && spot?.length === 3 && !row.scenario)
    return [{ id: "where:" + f.id, xyz_mm: spot as Vec3, kind: f.verdict === "FAIL" ? "failure" : "where", label: isGap(row) || !card ? findingLabel(f) : `${card.what}: ${card.actual}` }];
  if (row) return []; // the place of another row is not this one's
  const p = f.where?.xyz_mm;
  if (!p || p.length < 3) return [];
  const at = motion ? locationText(f.where, motion, name) : "";
  return [
    {
      id: "where:" + f.id,
      xyz_mm: p,
      kind: f.verdict === "FAIL" && !motion ? "failure" : "where",
      label: at || findingLabel(f),
    },
  ];
}

/** Solids a finding involves (for framing): moving solids and the counterparts of every recorded event together. */
export function findingSolids(f: Finding, motion: Motion | null): string[] {
  const s = new Set<string>([
    ...(motion?.moving ?? []),
    ...pairCounterpart(f, motion, null),
    ...motionEvents(f, motion).flatMap((e) => e.pair),
    ...(f.parts ?? []),
    ...(f.faces ?? []).map((x) => x.solid),
  ]);
  return [...s];
}

/**
 * The solid pair a measure-at-pose uses: the pair of the event in view (rc2: exactly that event after First failure or
 * Worst, else the recorded event nearest the shown pose). When that pair is not in the model there is nothing to measure:
 * another event's pair is never measured in its place. At rest: the two parts of the deciding statement, when that is a gap.
 */
export function measurePair(
  f: Finding | null,
  m: Motion | null,
  solidKeys: Set<string>,
  value?: number,
  picked?: EventKind | null,
): [string, string] | null {
  const view = eventInView(f, m, value, picked);
  // at rest only a gap between two parts can be measured on the model, and between the two parts of the deciding row (rc4)
  const s = m ? null : deciding(f);
  if (!m && !isGap(s)) return null;
  for (const c of view ? [view.pair] : [s?.between ?? f?.parts]) {
    const ok = (c ?? []).filter((k) => solidKeys.has(k));
    if (ok.length >= 2 && ok[0] !== ok[1]) return [ok[0], ok[1]];
  }
  if (view) return null;
  if (m && f) {
    const mover = m.moving.find((k) => solidKeys.has(k));
    const other = (f.parts ?? []).find((k) => solidKeys.has(k) && !m.moving.includes(k));
    if (mover && other) return [mover, other];
  }
  return null;
}

/** The parts of a model the comparison resolution needs (ModelInfo satisfies it). */
export interface ModelLike {
  root?: TreeNode | null;
  solids: { key: string; label: string; path: string }[];
  files?: { slot: number }[];
}

const selectorIndexCache = new WeakMap<TreeNode, Map<string, string[]>>();

/** selector → solids for every tree node that has a selector. */
export function selectorIndex(root: TreeNode): Map<string, string[]> {
  const hit = selectorIndexCache.get(root);
  if (hit) return hit;
  const idx = new Map<string, string[]>();
  const walk = (n: TreeNode) => {
    if (n.selector) idx.set(n.selector, n.solids);
    for (const c of n.children) walk(c);
  };
  walk(root);
  selectorIndexCache.set(root, idx);
  return idx;
}

/**
 * Solids named by node selectors, exactly as the result JSON states them: TreeNode.selector === s. With one input file
 * the "@slot:" prefix may be present on one side and not the other, so both forms are tried.
 */
export function resolveSelectors(selectors: string[], model: ModelLike): string[] {
  if (!model.root) return [];
  const idx = selectorIndex(model.root);
  const single = (model.files?.length ?? 1) <= 1;
  const out = new Set<string>();
  for (const s of selectors) {
    let hit = idx.get(s);
    if (!hit && single) {
      const bare = s.replace(/^@\d+:/, "");
      hit = idx.get(bare) ?? idx.get("@1:" + bare);
    }
    for (const k of hit ?? []) out.add(k);
  }
  return [...out];
}

/**
 * Solids of a part alias by name: a solid whose label, path or key tail equals the alias. A fallback only, used when the
 * comparison states no selectors for that side; the UI marks such rows "matched by name".
 */
export function aliasSolids(alias: string, solids: { key: string; label: string; path: string }[]): string[] {
  const a = alias.toLowerCase();
  const hit = solids.filter((s) => {
    const tail = s.path.split("/").pop()?.toLowerCase();
    return (
      s.label.toLowerCase() === a || s.path.toLowerCase() === a || tail === a || s.key.toLowerCase().endsWith(":" + a)
    );
  });
  return hit.map((s) => s.key);
}

export type PartResolution = { keys: string[]; by: "listed" | "selector" | "name" | "none" };

/** A comparison part's solids on one side: listed keys, else its selectors via the tree, else (marked) by name. */
export function resolvePartSolids(
  part: ComparisonView["parts"][number],
  side: "before" | "after",
  model?: ModelLike | null,
): PartResolution {
  const listed = (side === "before" ? part.solids_before : part.solids_after) ?? [];
  if (listed.length) return { keys: [...listed], by: "listed" };
  const nodes = (side === "before" ? part.nodes_before : part.nodes_after) ?? [];
  const sels = [
    ...((side === "before" ? part.selectors_before : part.selectors_after) ?? []),
    ...nodes.map((n) => n.selector).filter(Boolean),
  ];
  if (sels.length) return { keys: model ? resolveSelectors(sels, model) : [], by: "selector" };
  if (model) {
    const keys = aliasSolids(part.alias, model.solids);
    return { keys, by: keys.length ? "name" : "none" };
  }
  return { keys: [], by: "none" };
}

/** Changed parts' solids in a comparison, per side. */
export function changedSolids(cmp: ComparisonView, side: "before" | "after", model?: ModelLike | null): string[] {
  const out = new Set<string>();
  for (const p of cmp.parts ?? []) {
    if (!p.change || p.change === "unchanged" || p.change === "same") continue;
    for (const k of resolvePartSolids(p, side, model).keys) out.add(k);
  }
  return [...out];
}

/** The name of a part as the file spells it: the checker writes "coil_l3" for coil_L3. Only the spelling is taken over, never another name. */
export function spelled(alias: string, names: string[]): string {
  const same = (x: string) => x.toLowerCase().replace(/[^a-z0-9]+/g, "_");
  return names.length === 1 && same(names[0]) === same(alias) ? names[0] : alias;
}

export function linspace(min: number, max: number, n: number): number[] {
  if (n <= 1) return [min];
  const out: number[] = [];
  for (let i = 0; i < n; i++) out.push(i === n - 1 ? max : min + ((max - min) * i) / (n - 1));
  return out;
}

export function chunk<T>(xs: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < xs.length; i += size) out.push(xs.slice(i, i + size));
  return out;
}
