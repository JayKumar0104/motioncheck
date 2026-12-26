/**
 * Authoring store (phase12/SPEC.md 2, 3). Holds the open project document, the check being edited, its server preview
 * (compiled TOML, the checker's validation, the checker's face bindings) and pick mode. Lead-owned.
 *
 * The server is the authority: every keystroke that changes the spec asks it to compile and validate (debounced);
 * Save sends the same action with commit=true, and the server refuses it if the checker refuses the project or binds a
 * picked face differently (I5).
 */
import { create } from "zustand";
import { api, ApiError } from "../api";
import { afterChange, belongsTo, type Belongs } from "./belongs";
import type { Highlight, Mat4, Motion, PickEvent, Vec3 } from "../contract";
import { rotation, translation } from "../poses";
import {
  fitKeys,
  log,
  makeReport,
  refused,
  mayLeave,
  openProject,
  projectOpenHooks,
  refreshStale,
  resultHandlers,
  openStep,
  reportError,
  setLeftTab,
  setPickRequest,
  setPreview,
  setRightTab,
  startJob,
  toast,
  useStore,
  revalidateOpen,
  runProjectCheck,
} from "../store";
import { basename, dirname } from "../format";
import { FORMS, blankSpec, parseQuantity, type PartRoleDef } from "./forms";
import { resolveSelectors } from "../store/logic";
import { asMeasurement, atRest, closest, leftOut, NO_GAP, noPreview, positions, provenAll, type GapPreview } from "./sample";
import { draftState, type KeptDraft } from "../workflow/journey";
import { opensWith, relation, standing } from "../workflow/trial";
import type {
  ApplyResult,
  AuthoringAction,
  AuthoringDoc,
  CheckView,
  FacePair,
  FaceRef,
  FormId,
  PartRef,
  Spec,
} from "./types";

export type PickTarget =
  | { kind: "part"; role: string; multi: boolean }
  | { kind: "pair"; list: "pairs" | "interfaces"; index: number; side: "moving" | "base" }
  | { kind: "toolface"; which: "axis" | "target" }
  | { kind: "direction"; key: string; from: "face" };

export interface EditorState {
  /** the project, its version and the check in it that this form was opened for (belongs.ts) */
  on: Belongs;
  spec: Spec;
  replace: string | null;
  dirty: boolean;
  preview: ApplyResult | null;
  error: { code: string; message: string; field?: string | null } | null;
  busy: boolean;
  saving: boolean;
  pick: PickTarget | null;
  /** a part was chosen for a place where something stands already: the user is asked */
  second?: PartQuestion | null;
  /** preview playback 0..1 along the motion */
  t: number;
  playing: boolean;
  showToml: boolean;
  /** directions taken from a picked plane (value key -> the face's outward normal): re-oriented whenever the stroke
   * or the moving part changes (lane H D14); a manual edit of the vector drops the link */
  faceDirs?: Record<string, { n: Vec3; solid: string; face_index: number }>;
}

export interface AuthoringState {
  doc: AuthoringDoc | null;
  loading: boolean;
  error: string | null;
  editor: EditorState | null;
  /** labels of solids picked in this session (key -> label) */
  labels: Record<string, string>;
  /** phase 13 (A3): ghost the solids the edited check does not involve */
  focus: boolean;
  /** phase 13 (A5): the check selected in the list (shown by role, not edited) */
  focused: string | null;
  /** phase 13 (A1): the "new rigid group" form is open (also from the G shortcut) */
  /** the form for a group is asked for: a new one, or the group of this name */
  groupForm: boolean | string;
  /** the open form as it was before each change, for Undo */
  past: Spec[];
  future: Spec[];
  /** the gap at sampled positions of the open form, measured before any run */
  gap: GapPreview;
  /** something was typed or ticked in the open form for a group */
  groupTyped: boolean;
}

export const useAuthoring = create<AuthoringState>()(() => ({
  doc: null,
  loading: false,
  error: null,
  editor: null,
  labels: {},
  focus: typeof localStorage === "undefined" || localStorage.getItem("mc.focus") !== "0",
  focused: null,
  groupForm: false,
  past: [],
  future: [],
  gap: NO_GAP,
  groupTyped: false,
}));

const get = useAuthoring.getState;
const set = useAuthoring.setState;

/** Is this form still the open one? What was asked for it (a preview, a save, a face) is nobody else's. */
const stillOpen = (ed: EditorState): boolean => get().editor?.on.form === ed.on.form;
let forms = 0; // every opened form has its own number

// Browser review of rc4, N0: whatever replaces the open project (another one, a new one, a sample, a recent one, a second window's version, a file made the project's
// own) comes through here before anything is drawn. A form never stays open beside a project that it wasn't opened for, and neither do the drafts around it.
useAuthoring.subscribe((s, before) => {
  if (s.doc === before.doc && s.editor === before.editor) return;
  if (s.doc?.path !== before.doc?.path) set({ groupForm: false, groupTyped: false, focused: null, labels: {} });
  const ed = get().editor, doc = get().doc;
  if (!ed) return;
  const what = afterChange(ed, doc);
  if (what === "same") return;
  if (what === "close") {
    cancelEdit();
    // the user was asked before a project is left. What was typed after that, while the other one was being read, is kept for its own project (mc.draft.v1)
    if (ed.dirty && !ed.saving) toast("warn", `The unsaved edit of ${ed.spec.id} belongs to ${basename(ed.on.path)}: it opens again with that project`);
    return;
  }
  if (what === "rebind") {
    const taken = doc!.checks.map((c) => c.id), id = ed.replace === null && taken.includes(ed.spec.id) ? freeName(ed.spec.id, taken) : ed.spec.id; // a new check whose name was given away meanwhile
    set({ editor: { ...ed, on: { ...ed.on, sha256: doc!.sha256 }, spec: { ...ed.spec, id } } });
  }
  if (what === "reopen") {
    const now = doc!.checks.find((c) => c.ref === ed.replace)!;
    if (!now.editable || !now.spec) return cancelEdit();
    set({ editor: blankEditor(JSON.parse(JSON.stringify(now.spec)) as Spec, ed.replace, false, belongsTo(doc!, ed.replace, ++forms)), past: [], future: [], gap: NO_GAP });
  }
  if (what === "reopen") toast("info", `${basename(ed.on.path)} was changed: the form of ${ed.spec.id} shows the saved values now`);
  schedulePreview(0); // what the checker said was about the other version
});
/** Does the open form stand against other values that another window saved for this very check, or against a check that is gone? Then nothing is sent until the user has said which count. */
export function heldBack(ed: EditorState | null, doc: AuthoringDoc | null): { gone: boolean; now: CheckView | null } | null {
  if (!ed || !doc || afterChange(ed, doc) !== "hold") return null;
  const now = doc.checks.find((c) => c.ref === ed.replace) ?? null;
  return { gone: !now, now };
}
/** The user's answer. "mine": the form goes on from the version that the file has now, and saving it writes over that one, knowingly (a check that is gone becomes a new one). "theirs": the typing is given up. */
export function decideHeld(whose: "mine" | "theirs"): void {
  const { doc, editor: ed } = get(), held = heldBack(ed, doc);
  if (!ed || !doc || !held) return;
  if (whose === "theirs") return held.now ? startEdit(held.now) : cancelEdit();
  const replace = held.now ? ed.replace : null, id = held.now ? ed.spec.id : freeName(ed.spec.id, doc.checks.map((c) => c.id));
  set({ editor: { ...ed, on: belongsTo(doc, replace, ed.on.form), replace, spec: { ...ed.spec, id }, error: null } });
  schedulePreview(0);
}

// Browser review of rc5, documents, 7: a form that stays open reads its project's file again when that was changed by another window or an editor. Asked for when a form opens, when the window gets
// the focus, after a save that was refused, and every two seconds while a form is open (Workbench.tsx). The folder says whether the file was written to; only then is it read.
let looking: Promise<void> | null = null, reading: Promise<void> = Promise.resolve(), writing = 0, seen: { path: string; sha256: string; stamp: string } | null = null;
export async function followFile(): Promise<void> {
  const doc = get().doc;
  if (!doc || looking || writing || useStore.getState().connection !== "ok") return;
  looking = lookAt(doc).finally(() => (looking = null));
  await looking;
}
async function lookAt(doc: AuthoringDoc): Promise<void> {
  try {
    const e = (await api.fsList(dirname(doc.path))).entries.find((x) => x.name === basename(doc.path)), stamp = e ? `${e.mtime} ${e.size}` : null;
    if (stamp && seen?.path === doc.path && seen.sha256 === doc.sha256 && seen.stamp === stamp) return;
    const { sha256 } = await api.project(doc.path);
    if (!sha256 || writing || get().doc !== doc) return; // this page has written to it, or another project is open
    if (sha256 !== doc.sha256) {
      await openProject(doc.path, { again: true });
      await reading; // the checks and the form have the new version, too
    } else if (stamp) seen = { path: doc.path, sha256: doc.sha256, stamp };
  } catch {
    /* asked again at the next turn; a server that is gone is told by the connection itself */
  }
}

// Phase 18: a closed project leaves its panel, too (it stayed there, "runnable", under a top bar that said "No files open")
useStore.subscribe((s, before) => {
  if (before.project && !s.project) closeAuthoring();
});

// Phase 18: an unsaved form survives a reload of the page: it is kept for this tab until it is saved, cancelled or discarded,
// and opened again with its project. Nothing is written to the project file meanwhile.
const SS_DRAFT = "mc.draft.v1";
useAuthoring.subscribe((s, before) => {
  if (s.doc && s.doc.path !== before.doc?.path) queueMicrotask(reopenDraft);
  if (s.editor === before.editor) return;
  try {
    const on = s.editor?.on;
    if (s.editor?.dirty && on && s.doc?.path === on.path) {
      const d: KeptDraft = { project: on.path, sha256: on.sha256, was: on.was, replace: s.editor.replace, spec: s.editor.spec, id: s.editor.spec.id };
      sessionStorage.setItem(SS_DRAFT, JSON.stringify(d));
    } else if (before.editor && s.doc?.path === before.editor.on.path) sessionStorage.removeItem(SS_DRAFT); // else: closed because its project was left, and kept for it
  } catch {
    /* storage unavailable: the browser's own question before a reload remains */
  }
});
/** The draft of one form is not needed any more. */
function dropDraft(project: string, replace: string | null): void {
  try {
    const kept = JSON.parse(sessionStorage.getItem(SS_DRAFT) ?? "null") as KeptDraft | null;
    if (kept?.project === project && kept.replace === replace) sessionStorage.removeItem(SS_DRAFT);
  } catch {
    /* no storage: no draft */
  }
}
function reopenDraft(): void {
  if (get().editor) return;
  let kept: KeptDraft | null = null;
  try {
    kept = JSON.parse(sessionStorage.getItem(SS_DRAFT) ?? "null");
  } catch {
    return;
  }
  const state = draftState(kept, get().doc);
  if (state === "none" || !kept) return;
  if (state === "gone") {
    sessionStorage.removeItem(SS_DRAFT);
    toast("warn", `The unsaved edit of ${kept.id} was not reopened: the project no longer holds that check`, { detail: JSON.stringify(kept.spec) });
    return;
  }
  // where the file has other values for this check by now, the form stays with the version that it was typed on: it cannot be saved over them unseen
  const doc = get().doc!, now = belongsTo(doc, kept.replace, 0);
  openEditor(kept.spec as Spec, kept.replace, true, state === "changed" && kept.was !== now.was ? { path: kept.project, sha256: kept.sha256, was: kept.was ?? null } : now);
  toast(
    state === "changed" ? "warn" : "info",
    `Your unsaved edit of ${kept.id} is open again: save or cancel it in the Editor` +
      (state === "changed" ? ". The project file was changed since then: look at the values first" : ""),
  );
}

// a project opened anywhere (examples, a result's project, the file dialog) opens its authoring document too
let openSeq = 0; // Phase 17 (P7): of several projects opened in a row, the last one asked for stays
projectOpenHooks.push((path) => {
  if (get().doc?.path === path && !get().loading) {
    reading = reloadAuthoring();
    return;
  }
  const seq = ++openSeq;
  if (get().doc) set({ doc: null }); // the page names the other project from now on: the checks and the form of the former one don't stay beside it, not even if this one can't be read
  void api
    .authoringDoc(path)
    .then((doc) => {
      if (seq !== openSeq) return;
      set({ doc });
      // lane H recheck 2: a result of another project must not stay in the top bar and Findings under this one
      const norm = (p: string) => p.replace(/^\/private(?=\/(tmp|var)\/)/, "");
      const st = useStore.getState();
      const act = st.docs.find((d) => d.source.path === st.activeDocPath);
      const pf = act?.project?.file;
      if (pf && norm(pf) !== norm(path) && norm(pf) !== norm(doc.path))
        useStore.setState({ activeDocPath: null, overlay: null, compareRowId: null });
      // lane Q recheck nit 3: when the user opened a result of this project, keep it on screen (labelled by its own
      // provenance and staleness) instead of switching to the newest run
      const userPicked = !!pf && (norm(pf) === norm(path) || norm(pf) === norm(doc.path));
      void loadLatestResults(path, { keepActive: userPicked });
    })
    .catch((e) => log("warn", `The project editor could not read ${basename(path)}: ${errMsg(e).message}`));
});

/** Reopening a project shows its last verdicts: the newest MotionCheck and DFMA results in its results/ folder,
 * opened quietly and checked for staleness (I3). */
export async function loadLatestResults(path: string, opts: { keepActive?: boolean } = {}): Promise<void> {
  try {
    // Phase 17 (P7): a result the user opens while this is on its way is their choice; the newest run does not take its place
    const before = useStore.getState();
    const r = await api.latestResults(path);
    const st = useStore.getState();
    const chosen = st.docLoading !== null || st.activeDocPath !== before.activeDocPath || st.project !== before.project;
    // the newest state of the project's own file first; a later trial with another file is named beside it, and never takes its place (second cold user, 4)
    const { first, later } = opensWith(r.motioncheck, await api.deliveries(path).then((x) => x.deliveries, () => []), r.claims);
    const now = useStore.getState();
    if (now.project && now.project.path === before.project?.path)
      useStore.setState({ laterTrial: later ? { project: now.project.path, path: later.result, file: later.files.map((f) => f.name).join(" + "), verdict: later.verdict ?? "no verdict" } : null });
    const mc = opts.keepActive || chosen ? undefined : (first ?? undefined);
    if (mc && !st.docs.some((d) => d.source.path === mc)) {
      const { openEvidence, checkStale } = await import("../store");
      await openEvidence(mc, { quiet: true });
      void checkStale(mc);
    } else if (mc && !st.activeDocPath) {
      // already loaded (an earlier visit to this project): show it again, re-checked for staleness
      const { checkStale, setActiveDoc } = await import("../store");
      await setActiveDoc(mc);
      void checkStale(mc);
    }
    const df = r.dfma[0];
    if (df) resultHandlers["mcdfma-quiet"]?.(df, undefined as never);
  } catch {
    /* no results folder yet */
  }
}

/** The report of the result on the screen, always: with its hash, and as recorded when it is not current. Nothing on the screen: nothing is chosen for the user.
 * (Until Phase 19 the server chose the newest current run when the shown result was not current: FAIL on the screen, PASS in the file.) */
export async function exportReport(asItIs = false): Promise<void> {
  if (refused("report")) return;
  const st = useStore.getState();
  const shown = st.docs.find((d) => d.source.path === st.activeDocPath && d.findings.length > 0);
  if (!get().doc || !shown) return toast("warn", "There is no result on the screen to report. Run the checks, or open a result");
  // a trial has no guaranteed values: the user hears so before the page is written, with the one press that gives them
  if (!asItIs && standing(relation(shown, st.project), st.stale[shown.source.path]?.assessment?.status) === "trial") return useStore.setState({ trialExport: true });
  await revalidateOpen(true); // rc2: re-check open claims first
  makeReport(shown.source.path);
}

function errMsg(e: unknown): { code: string; message: string; field?: string | null } {
  if (e instanceof ApiError) return { code: e.code, message: e.message };
  if (e instanceof Error) return { code: "error", message: e.message };
  return { code: "error", message: String(e) };
}

// ------------------------------------------------------------------------------------------------ documents

export async function openAuthoring(path: string, opts: { loadModel?: boolean } = {}): Promise<AuthoringDoc | null> {
  if (get().doc && get().doc!.path !== path && !mayLeave("Open another project")) return null;
  const seq = ++openSeq;
  const shown = useStore.getState().activeDocPath;
  set({ loading: true, error: null });
  try {
    const doc = await api.authoringDoc(path);
    if (seq !== openSeq) return null;
    set({ doc, loading: false });
    // the existing project machinery (run options, jobs) follows the same file
    await openProject(path);
    if (opts.loadModel !== false) await ensureProjectModel(doc);
    if (seq !== openSeq) return null;
    const now = useStore.getState();
    void loadLatestResults(path, { keepActive: now.docLoading !== null || now.activeDocPath !== shown });
    return doc;
  } catch (e) {
    if (seq !== openSeq) return null;
    set({ loading: false, error: errMsg(e).message });
    reportError(`Could not open project ${basename(path)}`, e);
    return null;
  }
}

export async function reloadAuthoring(): Promise<void> {
  const d = get().doc;
  if (!d) return;
  try {
    const doc = await api.authoringDoc(d.path);
    if (get().doc?.path === d.path) set({ doc }); // P7: another project was opened meanwhile
  } catch (e) {
    reportError("Could not reload the project", e);
  }
}

/** Phase 19 (B8): the open form refuses to save because the project was changed in another window, and offers to read it again. What was typed stays. Where the other window changed this very check,
 * the form then asks whose values count (heldBack); elsewhere it goes on. */
export async function reloadForm(): Promise<void> {
  const before = get().doc;
  if (!before || !get().editor) return;
  let doc: AuthoringDoc;
  try {
    doc = await api.authoringDoc(before.path);
  } catch (e) {
    return reportError("Could not reload the project", e);
  }
  if (get().doc?.path !== before.path || !get().editor) return; // another project was opened meanwhile, or the form was closed
  set({ doc });
  const ed = get().editor;
  if (ed) set({ editor: { ...ed, error: null } });
  if (ed && !heldBack(ed, doc)) toast("info", "The project was reloaded. What you typed is kept");
  await openProject(doc.path, { again: true }); // its checks and its results elsewhere on the page
}

export function closeAuthoring(): void {
  if (!get().editor?.saving) cancelEdit(); // a save that is under way keeps the draft until it is answered
  set({ doc: null, error: null });
}

/** Load the project's own input STEP files (picks bind to them; I5). */
export async function ensureProjectModel(doc: AuthoringDoc | null = get().doc): Promise<boolean> {
  if (!doc) return false;
  const files = doc.inputs.filter((i) => i.exists).map((i) => i.file);
  if (!files.length || files.length !== doc.inputs.length) return false;
  const m = useStore.getState().model;
  if (m && m.files.length === files.length && m.files.every((f, i) => f === files[i])) return true;
  await openStep(files);
  return true;
}

export async function createProject(folder: string, name: string, steps: string[]): Promise<AuthoringDoc | null> {
  if (!mayLeave("Create another project")) return null; // unsaved edits of the open one: asked before anything is written
  try {
    const doc = await api.authoringNew(folder, name, steps);
    toast("info", `Created project ${doc.name ?? basename(doc.path)}`, { detail: doc.path });
    ++openSeq; // an answer for the former project comes too late
    set({ doc, focused: null });
    await openProject(doc.path);
    await ensureProjectModel(doc);
    setLeftTab("project");
    return doc;
  } catch (e) {
    reportError("Could not create the project", e);
    return null;
  }
}

// ------------------------------------------------------------------------------------------------ editor lifecycle

export function startNew(form: FormId, seed?: Partial<Spec>): void {
  const doc = get().doc;
  if (!doc) return;
  const taken = doc.checks.map((c) => c.id);
  const spec = { ...blankSpec(form, taken), ...(seed ?? {}) } as Spec;
  openEditor(spec, null);
}

export function startEdit(check: CheckView): void {
  if (!check.editable || !check.spec) {
    toast("warn", `${check.id} is kept exactly as written; it has no form`, { detail: check.not_editable_because ?? "" });
    return;
  }
  openEditor(JSON.parse(JSON.stringify(check.spec)) as Spec, check.ref);
}

const blankEditor = (spec: Spec, replace: string | null, dirty: boolean, on: Belongs): EditorState => ({
  on, spec, replace, dirty, preview: null, error: null, busy: false, saving: false, pick: null, t: 0, playing: false, showToml: false,
});

function openEditor(spec: Spec, replace: string | null, dirty = replace === null, on?: Omit<Belongs, "form">): void {
  const doc = get().doc;
  if (!doc) return; // a form without a project could not be saved anywhere
  // picks bind to the project's own inputs (I5): an open result of a revision is replaced by the project's model
  void ensureProjectModel().then(() => schedulePreview(0));
  set({ editor: blankEditor(spec, replace, dirty, { ...belongsTo(doc, replace, 0), ...on, form: ++forms }), past: [], future: [], gap: NO_GAP });
  setRightTab("editor");
  schedulePreview(0);
  void followFile(); // its values are those of the file as it was read last
}

export function cancelEdit(): void {
  stopPlay();
  setPickRequest(null);
  setPreview(null);
  set({ editor: null, past: [], future: [], gap: NO_GAP });
  if (useStore.getState().rightTab === "editor") setRightTab("findings");
}

export function updateSpec(fn: (s: Spec) => Spec | void): void {
  const ed = get().editor;
  if (!ed) return;
  const copy = JSON.parse(JSON.stringify(ed.spec)) as Spec;
  const out = fn(copy) ?? copy;
  const faceDirs = { ...(ed.faceDirs ?? {}) };
  for (const k of Object.keys(faceDirs)) {
    if (JSON.stringify(out.values[k]) !== JSON.stringify(ed.spec.values[k])) delete faceDirs[k];
  }
  // typing in one field is one step back, not one per letter
  const at = Date.now(), field = changedField(ed.spec, out), merge = field === lastField.name && at - lastField.at < 1500;
  lastField = { name: field, at };
  set((s) => ({ editor: { ...ed, spec: out, dirty: true, faceDirs }, past: merge ? s.past : [...s.past.slice(-49), ed.spec], future: [] }));
  reorientFaceDirections();
  schedulePreview();
}
let lastField = { name: "", at: 0 };
function changedField(a: Spec, b: Spec): string {
  const flat = (s: Spec) => ({ ...s, ...s.values, ...s.parts, ...s.faces }) as Record<string, unknown>;
  const [x, y] = [flat(a), flat(b)];
  return Object.keys({ ...x, ...y }).filter((k) => !["values", "parts", "faces"].includes(k) && JSON.stringify(x[k]) !== JSON.stringify(y[k])).join();
}
/** Take the last change of the open form back. false: no form is open, or nothing was changed in it. */
export function undoEdit(): boolean {
  const { editor, past, future } = get();
  const to = past.at(-1);
  if (!editor || !to) return false;
  lastField = { name: "", at: 0 };
  set({ editor: { ...editor, spec: to, dirty: true, faceDirs: {} }, past: past.slice(0, -1), future: [...future, editor.spec] });
  schedulePreview(0);
  return true;
}
export function redoEdit(): boolean {
  const { editor, past, future } = get();
  const to = future.at(-1);
  if (!editor || !to) return false;
  set({ editor: { ...editor, spec: to, dirty: true, faceDirs: {} }, future: future.slice(0, -1), past: [...past, editor.spec] });
  schedulePreview(0);
  return true;
}

export type Stroke = "insertion" | "removal" | "custom" | "unset";

function lengthOf(v: unknown): number | null {
  if (typeof v === "number") return v;
  if (typeof v === "string" && v.trim()) {
    const q = parseQuantity(v, "length");
    return "value" in q ? q.value : null;
  }
  return null;
}

export function strokeOf(spec: Spec): Stroke {
  const f = lengthOf(spec.values.from_mm);
  const t = lengthOf(spec.values.to_mm);
  if (f === null || t === null) return "unset";
  return t === 0 && f < 0 ? "insertion" : f === 0 && t > 0 ? "removal" : "custom";
}

function movingSolidsOf(ed: EditorState): Set<string> {
  const refs = ed.spec.parts.moving;
  return new Set<string>([
    ...(ed.preview?.roles?.moving ?? []),
    ...(Array.isArray(refs) ? refs.flatMap((r) => ("solid" in r ? [r.solid] : [])) : []),
  ]);
}

/** A plane's outward normal is the travel direction except when the face belongs to another part and the stroke is an
 * insertion (travel goes into that face). Removal leaves through it; a custom or unset stroke is not guessed. */
function orientFaceDir(ed: EditorState, rec: { n: Vec3; solid: string }): { v: Vec3; how: string } {
  const moving = movingSolidsOf(ed);
  const stroke = strokeOf(ed.spec);
  const onMover = moving.has(rec.solid);
  const flip = moving.size > 0 && !onMover && stroke === "insertion";
  const v = rec.n.map((x) => {
    const y = flip ? -x : x;
    return Math.abs(y) < 1e-12 ? 0 : Math.abs(Math.abs(y) - 1) < 1e-12 ? Math.sign(y) : y;
  }) as Vec3;
  const how = flip
    ? "the reversed outward normal (a face of another part: an insertion travels into it)"
    : !moving.size
      ? "the outward normal (pick the moving part first to orient it automatically)"
      : onMover
        ? "the outward normal (a face of the moving part)"
        : stroke === "removal"
          ? "the outward normal (a face of another part: a removal leaves through it)"
          : "the outward normal of another part's face (choose insertion or removal to orient it; check the preview)";
  return { v, how };
}

/** Keep face-derived directions consistent with the current stroke and moving part (never left stale). */
function reorientFaceDirections(): void {
  const ed = get().editor;
  if (!ed?.faceDirs || !Object.keys(ed.faceDirs).length) return;
  let changed = false;
  const values = { ...ed.spec.values };
  for (const [k, rec] of Object.entries(ed.faceDirs)) {
    const { v, how } = orientFaceDir(ed, rec);
    if (JSON.stringify(values[k]) !== JSON.stringify(v)) {
      values[k] = v;
      changed = true;
      toast("info", `${k} re-oriented to ${JSON.stringify(v)}: ${how}`, { detail: "The direction follows the picked face, the stroke and the moving part" });
    }
  }
  if (changed) {
    set({ editor: { ...ed, spec: { ...ed.spec, values }, dirty: true } });
    schedulePreview();
  }
}

let previewTimer: ReturnType<typeof setTimeout> | null = null;
let previewSeq = 0;

export function schedulePreview(ms = 350): void {
  if (previewTimer) clearTimeout(previewTimer);
  previewTimer = setTimeout(() => {
    previewTimer = null;
    void runPreview();
  }, ms);
}

function modelId(): string | null {
  return useStore.getState().model?.info.model_id ?? null;
}

async function runPreview(): Promise<void> {
  const { doc, editor } = get();
  if (!doc || !editor) return;
  const seq = ++previewSeq;
  if (heldBack(editor, doc)) return set({ editor: { ...editor, busy: false, error: null } }); // first the user says whose values count
  set({ editor: { ...editor, busy: true } });
  try {
    const action: AuthoringAction = { op: "put", spec: stripUi(editor.spec), replace: editor.replace };
    const res = await api.authoringApply({ path: editor.on.path, action, base_sha256: editor.on.sha256, model_id: modelId() });
    if (seq !== previewSeq || !stillOpen(editor)) return;
    set({ editor: { ...get().editor!, preview: res, error: null, busy: false } });
    applyPreviewToViewer();
    reorientFaceDirections();
    void sampleGap();
  } catch (e) {
    if (seq !== previewSeq || !stillOpen(editor)) return;
    // the project was saved while this was on its way (a group, for example): the question about the project as it is now is under way already
    if (errMsg(e).code === "conflict" && get().editor!.on.sha256 !== editor.on.sha256) return;
    if (errMsg(e).code === "conflict") {
      // another window wrote to it: the file is read again by itself. Only where that brings nothing new does the form ask for it (the button "Reload the project" came up for a moment each time)
      if (looking) await looking; // it may have begun before the file was written to
      await followFile();
      if (seq !== previewSeq || !stillOpen(editor) || get().doc?.sha256 !== editor.on.sha256) return;
    }
    set({ editor: { ...get().editor!, error: errMsg(e), busy: false, preview: null } });
    applyPreviewToViewer();
  }
}

function stripUi(spec: Spec): Spec {
  const s = { ...spec };
  delete (s as { origin?: unknown }).origin;
  return s;
}

/** Written only into the project that the form was opened for, and only over the version of the check that it was opened on: the server compares `base_sha256`. */
export async function saveEdit(): Promise<boolean> {
  const { doc, editor } = get();
  if (!doc || !editor) return false;
  if (doc.path !== editor.on.path) {
    toast("error", `Not saved: this form belongs to ${basename(editor.on.path)}, and ${basename(doc.path)} is open`);
    return false;
  }
  if (heldBack(editor, doc)) {
    toast("warn", "Not saved: this check was changed in another window. First say in the form whose values count");
    return false;
  }
  set({ editor: { ...editor, saving: true } });
  ++writing;
  try {
    const action: AuthoringAction = { op: "put", spec: stripUi(editor.spec), replace: editor.replace };
    const res = await api.authoringApply({
      path: editor.on.path,
      action,
      base_sha256: editor.on.sha256,
      model_id: modelId(),
      commit: true,
    });
    if (stillOpen(editor)) cancelEdit();
    else dropDraft(editor.on.path, editor.replace); // its project was left while the save was under way: it is saved now, so there is no draft of it any more
    if (res.document && get().doc?.path === doc.path) set({ doc: res.document }); // another project may be open by now: it stays
    toast("info", get().doc?.path === doc.path ? `Saved ${editor.spec.id} to ${basename(doc.path)}` : `Saved ${editor.spec.id} to ${basename(doc.path)}, which is not open any more`, {
      detail: res.history ? `previous version kept in ${res.history}` : undefined,
    });
    log("info", `Saved ${editor.spec.id}`, res.diff);
    if (get().doc?.path === doc.path) await openProject(doc.path);
    return true;
  } catch (e) {
    const m = errMsg(e);
    if (stillOpen(editor)) set({ editor: { ...get().editor!, saving: false, error: m } });
    if (stillOpen(editor) || get().doc?.path === doc.path) toast("error", `Not saved: ${m.message}`);
    else toast("error", `${editor.spec.id} was not saved to ${basename(doc.path)}: ${m.message}`, { todo: "What you typed opens again with that project." });
    if (m.code === "conflict") setTimeout(() => void followFile(), 0);
    return false;
  } finally {
    --writing;
  }
}

/** `what`: said when it is done; null: the caller says it. `of`: the project that it was filled in for. null is answered, too, when another project is open by the
 * time it is done: what the caller does next is then not about the open one. */
async function commitAction(action: AuthoringAction, what: string | null, of = get().doc?.path): Promise<ApplyResult | null> {
  const doc = get().doc;
  if (!doc || !of) return null;
  if (doc.path !== of) {
    toast("error", `Not changed: this belongs to ${basename(of)}, and ${basename(doc.path)} is open`);
    return null;
  }
  ++writing;
  try {
    const res = await api.authoringApply({ path: doc.path, action, base_sha256: doc.sha256, model_id: modelId(), commit: true });
    if (get().doc?.path !== doc.path) {
      toast("info", `${what ?? "Changed"}, in ${basename(doc.path)}`);
      return null;
    }
    if (res.document) set({ doc: res.document });
    refreshStale();
    if (what) toast("info", what, { detail: res.removed.length ? `also removed: ${res.removed.join("; ")}` : undefined });
    await openProject(doc.path);
    if (get().editor) schedulePreview(0); // a group that the open form uses may have other parts now: its preview names them
    return res;
  } catch (e) {
    reportError(what ? `${what}: failed` : "Not changed", e);
    return null;
  } finally {
    --writing;
  }
}

/** Make a loaded revision the project's input (copied into inputs/); requirements are unchanged. */
export async function adoptInput(role: string, path: string): Promise<boolean> {
  const res = await commitAction({ op: "set_input", role, path }, `${basename(path)} is the project's file now`);
  if (!res) return false;
  const { forgetTried, setRunInput } = await import("../store");
  setRunInput(role, null);
  forgetTried(role);
  useStore.setState({ laterTrial: null }); // what was tried later is the project's file now, or older than it
  await ensureProjectModel(res.document ?? get().doc);
  return true;
}

/** One press for all of it: the file that was tried becomes the project's own, and the checks run on it, compared with the last result of another file (not with
 * the trial, which is of the same one). Guaranteed values come from that run, by the same rules as ever. */
export async function takeOverAndRun(): Promise<void> {
  if (refused("project check")) return; // before the file is taken over
  const st = useStore.getState(), doc = st.docs.find((d) => d.source.path === st.activeDocPath) ?? null, r = relation(doc, st.project);
  if (!doc || !r?.file || standing(r, st.stale[doc.source.path]?.assessment?.status) !== "trial") return;
  const { comparedWith, setRunOptions } = await import("../store");
  const baseline = await comparedWith(r.role, (doc.inputs.find((i) => i.role === r.role) ?? doc.inputs[0])?.sha256);
  if (!(await adoptInput(r.role, r.file))) return;
  setRunOptions({ inputs: {}, baseline });
  await runVerification();
}

export function openGroupForm(open: boolean | string = true): void {
  set({ groupForm: open });
}

/** phase 13 (A1): create or edit a rigid group from picked solids or aliases (the checker's load_project decides). */
export async function putGroup(name: string, members: PartRef[], basis: string | null, replace: string | null = null, of = get().doc?.path): Promise<boolean> {
  const res = await commitAction({ op: "put_group", name, members, basis, replace }, replace ? `Group ${name} updated` : `Group ${name} created`, of);
  return !!res;
}

/** An allowed name (lower-case letters, digits, _; a letter first) made of what the user typed: "Service tray" is service_tray. */
export function groupName(typed: string): string {
  const s = typed.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
  return !s ? "" : /^[a-z]/.test(s) ? s : `g_${s}`;
}
export function freeName(name: string, taken: string[]): string {
  let n = name;
  for (let i = 2; taken.includes(n); i++) n = `${name}_${i}`;
  return n;
}

export async function deleteGroup(name: string): Promise<void> {
  await commitAction({ op: "delete_group", name }, `Group ${name} deleted`);
}

export async function deleteCheck(c: CheckView): Promise<void> {
  if (get().editor?.replace === c.ref) cancelEdit();
  const spec = c.spec ? (JSON.parse(JSON.stringify(c.spec)) as Spec) : null;
  const path = get().doc?.path;
  const res = await commitAction({ op: "delete", ref: c.ref }, null);
  if (!res) return;
  toast("info", `Deleted the check ${c.id}`, {
    detail: res.removed.length ? `also removed: ${res.removed.join("; ")}` : undefined,
    ...(spec ? { action: { label: "Put it back", run: () => void (get().doc?.path === path && commitAction({ op: "put", spec: stripUi(spec), replace: null }, `The check ${c.id} is back`)) } } : {}),
  });
}

export async function duplicateCheck(c: CheckView): Promise<void> {
  const res = await commitAction({ op: "duplicate", ref: c.ref }, `Duplicated ${c.id}`);
  const nc = res?.document?.checks.find((x) => x.ref === res.ref);
  if (nc) startEdit(nc);
}

// ------------------------------------------------------------------------------------------------ picking

const PICK_TEXT: Record<string, string> = {
  part: "Click a part in the view",
  pair: "Click the face",
  toolface: "Click the face",
  direction: "Click a planar or cylindrical face",
};

export function beginPick(target: PickTarget, label: string): void {
  if (!get().editor) return;
  // phase 13 fix: replacing an active pick cancels the previous request first (its onCancel clears editor.pick),
  // and only then records the new target; the old order left the new pick without a target, so clicks were ignored
  const req = {
    label: `${PICK_TEXT[target.kind]}: ${label}`,
    wantFace: target.kind !== "part",
    onPick: (e: PickEvent) => void onPick(e),
    onCancel: () => {
      const cur = get().editor;
      if (cur && useStore.getState().pickRequest === req) set({ editor: { ...cur, pick: null } });
    },
  };
  setPickRequest(req);
  const ed = get().editor;
  if (ed) set({ editor: { ...ed, pick: target } });
}

export function endPick(): void {
  setPickRequest(null);
  const ed = get().editor;
  if (ed) set({ editor: { ...ed, pick: null } });
}

function solidLabel(key: string): string {
  const m = useStore.getState().model;
  return m?.info.solids.find((s) => s.key === key)?.label ?? key;
}

/** What a part of the form is called on the screen. */
export function refName(r: PartRef): string {
  return "alias" in r ? r.alias : "group" in r ? r.group : "solid" in r ? (get().labels[r.solid] ?? solidLabel(r.solid)) : r.node;
}
/** The solids of a part, a named part or a group, as the page resolves them (the checker resolves them itself; the preview shows its answer). */
export function solidsOfRef(r: PartRef): string[] {
  const doc = get().doc, info = useStore.getState().model?.info;
  if ("solid" in r) return [r.solid];
  if (!doc || !info || "node" in r) return [];
  if ("group" in r) return [...new Set((doc.groups.find((g) => g.name === r.group)?.members ?? []).flatMap((alias) => solidsOfRef({ alias })))];
  const p = doc.parts.find((x) => x.alias === r.alias);
  if (!p) return doc.groups.some((g) => g.name === r.alias) ? solidsOfRef({ group: r.alias }) : [];
  const slot = Math.max(1, doc.inputs.findIndex((x) => x.role === p.input) + 1);
  return resolveSelectors(p.select.map((x) => (x.startsWith("@") || info.files.length < 2 ? x : `@${slot}:${x}`)), info);
}
/** The named parts of a group (or the named part itself) that are not in the open model. */
export function missingOf(r: PartRef): string[] {
  const names = "group" in r ? (get().doc?.groups.find((g) => g.name === r.group)?.members ?? []) : "alias" in r ? [r.alias] : [];
  return names.filter((alias) => !solidsOfRef({ alias }).length);
}
const sameRef = (a: PartRef, b: PartRef) => {
  if (JSON.stringify(a) === JSON.stringify(b)) return true;
  if ("group" in a !== "group" in b) return false;
  const x = solidsOfRef(a), y = solidsOfRef(b);
  return x.length > 0 && x.length === y.length && x.every((k) => y.includes(k));
};

/** A question that waits for the user: something stands in this place already. */
export interface PartQuestion {
  role: string;
  had: PartRef | "*";
  ref: PartRef;
}
export type PartAnswer = "together" | "only" | "keep";
/** The question, as long as what it is about still stands there. */
export function openQuestion(ed: EditorState | null | undefined): PartQuestion | null {
  const q = ed?.second;
  if (!ed || !q) return null;
  return JSON.stringify(ed.spec.parts[q.role]) === JSON.stringify(q.had === "*" ? "*" : [q.had]) ? q : null;
}
/** What it can be answered with. Nothing is ever replaced without one of these. */
export function answersTo(q: PartQuestion, def: PartRoleDef): { how: PartAnswer; label: string }[] {
  const b = refName(q.ref), verb = q.role === "moving" ? "Move" : "Take";
  if (q.had === "*") return [{ how: "keep", label: "Keep every other part" }, { how: "only", label: `Only against ${b}` }];
  const a = refName(q.had), ga = "group" in q.had, gb = "group" in q.ref;
  return [
    ...(def.groups ? [{ how: "together" as const, label: ga && gb ? `${verb} both groups together` : ga ? "Add it to the group" : gb ? `Add ${a} to the group` : `${verb} both together` }] : []),
    { how: "only", label: `${verb} only ${gb ? `the group ${b}` : ga ? "this part" : b}` },
    { how: "keep", label: ga ? "Keep the group" : `Keep ${a}` },
  ];
}
/** The group that takes the new part: the chosen one, unless another check uses it, too, or two groups meet: then a new one is made and the old ones stay. */
export function groupPlan(q: PartQuestion, editing: string | null): { name: string; members: PartRef[]; replace: string | null; keepsFor: string[] } | null {
  const doc = get().doc;
  if (!doc || q.had === "*") return null;
  const of = (r: PartRef): PartRef[] => ("group" in r ? (doc.groups.find((g) => g.name === r.group)?.members ?? []).map((alias) => ({ alias })) : [r]);
  const members: PartRef[] = [];
  for (const m of [...of(q.had), ...of(q.ref)]) if (!members.some((x) => sameRef(x, m))) members.push(m);
  const groups = [q.had, q.ref].filter((r): r is { group: string } => "group" in r);
  const others = groups.length === 1 ? (doc.groups.find((g) => g.name === groups[0].group)?.used_by ?? []).filter((u) => u !== editing) : [];
  if (groups.length === 1 && !others.length) return { name: groups[0].group, members, replace: groups[0].group, keepsFor: [] };
  const base = groups.length ? groups[0].group.replace(/_\d+$/, "") : groupName(refName(q.had)) + "_group";
  return { name: freeName(base, doc.groups.map((g) => g.name)), members, replace: null, keepsFor: others.map((u) => u.split(/[:/]/).pop()!) };
}

/** A part was chosen for a place of the form, from a list or in the view. A place that takes several gets it added. Where something stands already that would have
 * to give way (a part, a group, "every other part"), the user is asked: nothing is replaced in silence, whatever was chosen before. */
export function choosePart(role: string, ref: PartRef): void {
  const ed = get().editor, def = ed && FORMS[ed.spec.form].roles.find((r) => r.key === role);
  if (!ed || !def) return;
  const cur = ed.spec.parts[role], list = cur === "*" || !cur ? [] : cur;
  const inside = list.find((r) => "group" in r && !("group" in ref) && solidsOfRef(ref).length > 0 && solidsOfRef(ref).every((k) => solidsOfRef(r).includes(k)));
  if (inside) return void toast("info", `${refName(ref)} is in the group ${refName(inside)} already`);
  if (list.some((r) => sameRef(r, ref))) return set({ editor: { ...ed, second: null } });
  // a movement is asked about: fewer obstacles can hide a collision. A gap at rest is about two named parts; there the form says all the time how many it leaves out
  if (cur === "*" && role !== "against") return set({ editor: { ...ed, second: { role, had: "*", ref } } });
  if (def.one && list.length) return set({ editor: { ...ed, second: { role, had: list[0], ref } } });
  set({ editor: { ...ed, second: null } });
  updateSpec((s) => void (s.parts[role] = [...list, ref]));
}
/** The user's answer: a group of both (written into the project, because the checker moves groups by name), the new one alone, or everything as it was. */
export async function answerSecond(how: PartAnswer, basis = ""): Promise<boolean> {
  const ed = get().editor, q = openQuestion(ed);
  if (!ed || !q) return false;
  if (how !== "together") {
    set({ editor: { ...ed, second: null } });
    if (how === "only") updateSpec((s) => void (s.parts[q.role] = [q.ref]));
    return true;
  }
  const plan = groupPlan(q, ed.replace);
  if (!plan) return false;
  const old = plan.replace ? (get().doc?.groups.find((g) => g.name === plan.replace)?.basis ?? null) : null;
  if (!(await putGroup(plan.name, plan.members, basis || old, plan.replace, ed.on.path))) return false;
  const now = get().editor;
  if (!now || !stillOpen(ed)) return false;
  set({ editor: { ...now, second: null } });
  updateSpec((s) => void (s.parts[q.role] = [{ group: plan.name }]));
  return true;
}

async function onPick(e: PickEvent): Promise<void> {
  const ed = get().editor;
  if (!ed || !ed.pick || !e.solid) return;
  const t = ed.pick;
  set((s) => ({ labels: { ...s.labels, [e.solid as string]: solidLabel(e.solid as string) } }));
  if (t.kind === "part") {
    choosePart(t.role, { solid: e.solid });
    if (!t.multi) endPick();
    return;
  }
  if (!e.face_index) {
    toast("warn", "No face under the cursor: click directly on a face");
    return;
  }
  const fr: FaceRef = { solid: e.solid, face_index: e.face_index };
  if (t.kind === "pair") {
    updateSpec((s) => {
      const list = (s.faces[t.list] ?? []) as FacePair[];
      const row = list[t.index] ?? { moving: null, base: null };
      row[t.side] = fr;
      list[t.index] = row;
      s.faces[t.list] = list;
      // the base face of a seat gives the lift direction (its outward normal), unless the user set one
      if (s.form === "lift_off" && t.side === "base" && !s.values.normal) void fillNormalFromFace(fr, "normal");
      // the moving and base sides of one pair are both needed: continue with the other side
    });
    const other = t.side === "moving" ? "base" : "moving";
    const row = ((get().editor?.spec.faces[t.list] ?? []) as FacePair[])[t.index];
    if (row && !row[other]) beginPick({ ...t, side: other }, `${other} face of ${t.list === "pairs" ? "pair" : "interface"} ${t.index + 1}`);
    else endPick();
    return;
  }
  if (t.kind === "toolface") {
    updateSpec((s) => {
      s.faces[t.which] = fr;
      if (!s.parts.screw || s.parts.screw === "*" || !s.parts.screw.length) s.parts.screw = [{ solid: e.solid as string }];
    });
    if (t.which === "axis" && !(get().editor?.spec.faces.target && "face_index" in (get().editor?.spec.faces.target as object)))
      beginPick({ kind: "toolface", which: "target" }, "the screw head's top face (target)");
    else endPick();
    return;
  }
  if (t.kind === "direction") {
    await fillNormalFromFace(fr, t.key);
    if (stillOpen(ed)) endPick();
  }
}

/** Direction from a face: a plane's outward normal or a cylinder's axis (exact, from the server's face query). */
async function fillNormalFromFace(fr: { solid: string; face_index: number }, key: string): Promise<void> {
  const m = useStore.getState().model, asked = get().editor;
  if (!m || !asked) return;
  try {
    const info = await api.face(m.info.model_id, fr.solid, fr.face_index);
    if (!stillOpen(asked)) return; // another form is open by now
    let v: Vec3 | null = null;
    if (info.plane) v = info.plane.normal;
    else if (info.cylinder) v = info.cylinder.axis_direction;
    if (!v) {
      toast("warn", `Face ${fr.face_index} is a ${info.surface}: pick a planar or cylindrical face for a direction`);
      return;
    }
    const clean0 = v.map((x) => (Math.abs(x) < 1e-12 ? 0 : Math.abs(Math.abs(x) - 1) < 1e-12 ? Math.sign(x) : x)) as Vec3;
    const ed = get().editor;
    if (!ed) return;
    let clean = clean0;
    let how = "the axis";
    if (info.plane) {
      const rec = { n: clean0, solid: fr.solid, face_index: fr.face_index };
      ({ v: clean, how } = orientFaceDir(ed, rec));
      updateSpec((s) => {
        s.values[key] = clean;
      });
      // the link is recorded after updateSpec (which drops links of vectors it changes)
      set({ editor: { ...get().editor!, faceDirs: { ...(get().editor!.faceDirs ?? {}), [key]: rec } } });
    } else {
      updateSpec((s) => {
        s.values[key] = clean;
      });
    }
    log("info", `${key} from ${how} of ${solidLabel(fr.solid)} face ${fr.face_index}`, JSON.stringify(clean));
    toast("info", `${key} = ${JSON.stringify(clean)} from ${how}`, { detail: "It follows the stroke and the moving part until you edit it; check the motion preview" });
  } catch (e) {
    reportError("Could not read the face", e);
  }
}

// ------------------------------------------------------------------------------------------------ preview in the viewer

let playTimer = 0;
let playLast = 0;

export function setPreviewT(t: number): void {
  const ed = get().editor;
  if (!ed) return;
  set({ editor: { ...ed, t: Math.max(0, Math.min(1, t)) } });
  applyPreviewToViewer();
}

export function togglePlay(): void {
  const ed = get().editor;
  if (!ed) return;
  if (ed.playing) return stopPlay();
  set({ editor: { ...ed, playing: true, t: ed.t >= 1 ? 0 : ed.t } });
  playLast = performance.now();
  const step = (now: number) => {
    const cur = get().editor;
    if (!cur || !cur.playing) return;
    const dt = (now - playLast) / 1000;
    playLast = now;
    const nt = cur.t + dt / 2.5;
    set({ editor: { ...cur, t: nt >= 1 ? 1 : nt, playing: nt < 1 } });
    applyPreviewToViewer();
    if (nt < 1) playTimer = requestAnimationFrame(step);
  };
  playTimer = requestAnimationFrame(step);
}

export function stopPlay(): void {
  if (playTimer) cancelAnimationFrame(playTimer);
  const ed = get().editor;
  if (ed?.playing) set({ editor: { ...ed, playing: false } });
}

/** What is asked for in the open form, in mm. */
export const neededGap = (ed: EditorState | null): number | null => (ed ? lengthOf(ed.spec.values.min_clearance_mm) : null);

/** Measure the gap at the sampled positions of the open form. The newest question wins; an answer for a form that has changed is dropped. */
async function sampleGap(): Promise<void> {
  const { editor: ed, doc, gap: before } = get();
  const model = useStore.getState().model;
  if (!ed?.preview || !doc || !model) return;
  const roles = ed.preview.roles ?? {};
  const pv = ed.preview.preview ?? null;
  const moves = !!FORMS[ed.spec.form]?.motion;
  const off = (why: string) => {
    set({ gap: { ...NO_GAP, why } });
    applyPreviewToViewer();
  };
  const no = noPreview(ed.spec, doc, roles, moves);
  if (no) return off(no);
  if (moves && !pv) return off("Choose the direction and the travel.");
  const moving = moves ? pv!.moving : (roles.parts ?? []);
  const role = roles.obstacles ? "obstacles" : "against";
  const out = new Set([...leftOut(ed.spec.form, roles), ...(roles.exclude ?? []), ...moving]);
  const against = (roles[role]?.length ? roles[role] : (resolveStar(ed, doc, model.info.solids, moves ? "obstacles" : "against")?.keys ?? [])).filter((k) => !out.has(k));
  if (!against.length) return off("There is no other part to keep clear of.");
  const [from, to] = pv?.kind === "rotation" && pv.rotation ? [pv.rotation.from_deg, pv.rotation.to_deg] : pv?.translation ? [pv.translation.from_mm, pv.translation.to_mm] : [0, 0];
  const motion = pv ? ({ ...atRest, kind: pv.kind, moving, translation: pv.translation, rotation: pv.rotation } as Motion) : atRest;
  const key = JSON.stringify([model.info.model_id, moving, against, pv]);
  if (before.key === key && before.status !== "off") return applyPreviewToViewer();
  set({ gap: { ...NO_GAP, key, status: "running" } });
  try {
    const r = await api.probe({ model_id: model.info.model_id, motion, moving, against, values: positions(from, to), present: [...moving, ...against] });
    if (get().gap.key !== key || !get().editor) return;
    set({ gap: { key, status: "done", points: r.samples, proven: provenAll(r) } });
    // the view goes to the closest of the positions: there the dimension and the arrow say the most
    const c = closest(r.samples);
    if (c && to !== from && !get().editor!.playing) setPreviewT((c.value - from) / (to - from));
    else applyPreviewToViewer();
  } catch (e) {
    if (get().gap.key === key) off(`Not measured: ${errMsg(e).message}`);
  }
}

/** The motion value at preview position t (mm or deg). */
export function previewValue(ed: EditorState | null): number | null {
  const pv = ed?.preview?.preview;
  if (!pv) return null;
  if (pv.kind === "translation" && pv.translation) return pv.translation.from_mm + (pv.translation.to_mm - pv.translation.from_mm) * ed!.t;
  if (pv.kind === "rotation" && pv.rotation) return pv.rotation.from_deg + (pv.rotation.to_deg - pv.rotation.from_deg) * ed!.t;
  return null;
}

function roleHighlights(ed: EditorState): Highlight[] {
  const out: Highlight[] = [];
  const roles = ed.preview?.roles ?? {};
  const roleOf: Record<string, Highlight["role"]> = {
    moving: "moving",
    parts: "moving",
    board: "moving",
    screw: "moving",
    base: "base",
    against: "obstacle",
    obstacles: "obstacle",
    mounts: "base",
    stop: "base",
  };
  for (const [r, keys] of Object.entries(roles)) {
    const hr = roleOf[r];
    if (!hr) continue;
    for (const k of keys) out.push({ solid: k, role: hr });
  }
  // picks not yet bound (no preview yet): show them too; exclusions are never highlighted (they are ghosted)
  for (const [role, refs] of Object.entries(ed.spec.parts)) {
    if (refs === "*" || role === "exclude") continue;
    for (const r of refs) if ("solid" in r && !out.some((h) => h.solid === r.solid)) out.push({ solid: r.solid, role: "selected" });
  }
  const faces: FaceRef[] = [];
  for (const list of [ed.spec.faces.pairs ?? [], ed.spec.faces.interfaces ?? []])
    for (const p of list) for (const f of [p.moving, p.base]) if (f) faces.push(f);
  for (const f of [ed.spec.faces.axis, ed.spec.faces.target]) if (f) faces.push(f);
  for (const f of faces) if ("face_index" in f) out.push({ solid: f.solid, face_index: f.face_index, role: "limiting" });
  return out;
}

export function applyPreviewToViewer(): void {
  const ed = get().editor;
  if (!ed) {
    setPreview(null);
    return;
  }
  const pv = ed.preview?.preview ?? null;
  const poses: Record<string, Mat4> = {};
  let motion: Motion | null = null;
  const v = previewValue(ed);
  if (pv && v !== null) {
    if (pv.kind === "translation" && pv.translation) {
      const m = translation(pv.translation.direction, v);
      for (const k of pv.moving) poses[k] = m;
      motion = {
        id: "__preview__",
        finding_id: "",
        kind: "translation",
        moving: pv.moving,
        translation: pv.translation,
        param: { name: "s", unit: "mm", min: pv.translation.from_mm, max: pv.translation.to_mm, convention: "preview" },
        tracks: { certified: [], sampled: [] },
        witness_poses: [],
      };
    } else if (pv.kind === "rotation" && pv.rotation) {
      const r = pv.rotation;
      const m = rotation(r.axis_point_mm, r.axis_direction, v);
      for (const k of pv.moving) poses[k] = m;
      motion = {
        id: "__preview__",
        finding_id: "",
        kind: "rotation",
        moving: pv.moving,
        rotation: r,
        param: { name: "angle", unit: "deg", min: r.from_deg, max: r.to_deg, convention: "preview" },
        tracks: { certified: [], sampled: [] },
        witness_poses: [],
      };
    }
  }
  const focusOn = useAuthoring.getState().focus;
  const roles = ed.preview?.roles ?? {};
  const focusKeys = focusOn
    ? [...new Set(Object.entries(roles).filter(([r]) => r !== "exclude").flatMap(([, ks]) => ks))]
    : [];
  // picked solids not bound yet are part of the focus too (exclusions never are)
  const excludedPicks: string[] = [];
  for (const [role, refs] of Object.entries(ed.spec.parts)) {
    if (refs === "*") continue;
    for (const r of refs) {
      if (!("solid" in r)) continue;
      if (role === "exclude") excludedPicks.push(r.solid);
      else if (focusOn && !focusKeys.includes(r.solid)) focusKeys.push(r.solid);
    }
  }
  // the dimension stands only at a pose that was measured: between two of them there is none
  const gap = get().gap;
  const here = gap.status === "done" ? gap.points.find((p) => !motion || (v !== null && Math.abs(p.value - v) < 1e-6)) : undefined;
  if (here && focusKeys.length && !focusKeys.includes(here.pair[1])) focusKeys.push(here.pair[1]);
  const end = pv?.kind === "translation" && pv.translation ? translation(pv.translation.direction, pv.translation.to_mm) : pv?.kind === "rotation" && pv.rotation ? rotation(pv.rotation.axis_point_mm, pv.rotation.axis_direction, pv.rotation.to_deg) : null;
  setPreview({
    gap: here ? { measurement: asMeasurement(here, gap.proven, !!motion), needs: neededGap(ed) } : null,
    ghosts: pv && end && ed.t < 0.999 ? { keys: pv.moving, mat4: end } : null,
    poses,
    motion,
    highlights: [...roleHighlights(ed), ...(here ? [{ solid: here.pair[1], role: "obstacle" as const }] : [])],
    focus: focusKeys.length ? focusKeys : null,
    focusLabel: focusKeys.length ? `editing ${ed.spec.id || "a new check"}` : null,
    excluded: [...new Set([...(roles.exclude ?? []), ...excludedPicks])],
    primary: primaryOf(roles, ed),
  });
}

/** The check's own parts (moving, measured, board, screw), as opposed to its counterparts. */
function primaryOf(roles: Record<string, string[]>, ed?: EditorState): string[] {
  const out = new Set<string>();
  for (const r of ["moving", "parts", "board", "screw"]) for (const k of roles[r] ?? []) out.add(k);
  if (ed)
    for (const r of ["moving", "parts", "board", "screw"]) {
      const refs = ed.spec.parts[r];
      if (refs && refs !== "*") for (const x of refs) if ("solid" in x) out.add(x.solid);
    }
  return [...out];
}

/** phase 13 (A3): ghost everything the edited check does not involve (display only; default on). */
export function setFocusMode(on: boolean): void {
  set({ focus: on });
  if (typeof localStorage !== "undefined") localStorage.setItem("mc.focus", on ? "1" : "0");
  applyPreviewToViewer();
}

/** phase 13 (A5): a check selected in the list is shown by role (parts, obstacles, exclusions) without editing it. */
export async function focusCheck(c: CheckView): Promise<void> {
  const doc = get().doc;
  const model = useStore.getState().model;
  if (!doc || !c.spec) return;
  if (get().editor) return;            // the editor owns the preview while it is open
  set({ focused: c.ref });
  if (!model) return;
  try {
    const r = await api.authoringApply({
      path: doc.path,
      action: { op: "put", spec: c.spec, replace: c.ref },
      base_sha256: doc.sha256,
      model_id: model.info.model_id,
      commit: false,
    });
    if (get().focused !== c.ref || get().editor) return;
    const roles = r.roles ?? {};
    const hl: Highlight[] = [];
    const roleOf: Record<string, Highlight["role"]> = { moving: "moving", parts: "moving", board: "moving", screw: "moving", base: "base", mounts: "base", stop: "base", against: "obstacle", obstacles: "obstacle" };
    for (const [role, ks] of Object.entries(roles)) {
      const hr = roleOf[role];
      if (hr) for (const k of ks) hl.push({ solid: k, role: hr });
    }
    const keys = [...new Set(Object.entries(roles).filter(([role]) => role !== "exclude").flatMap(([, ks]) => ks))];
    setPreview({ poses: {}, motion: null, highlights: hl, focus: keys.length ? keys : null, focusLabel: c.id, excluded: roles.exclude ?? null, fromCheck: true, primary: primaryOf(roles) });
    if (keys.length) fitKeys(keys);
  } catch (e) {
    log("warn", `Could not show ${c.id}: ${errMsg(e).message}`);
  }
}

/** phase 13 (A4): every solid a star role ("every other part") covers, resolved for display from the loaded model:
 * the solids present in the check's state (its remove lists along the `from` chain applied, or its explicit present
 * list), less the moving or measured parts and the exclusions. */
export function resolveStar(
  ed: EditorState,
  doc: AuthoringDoc,
  solids: { key: string }[],
  roleKey: string,
): { keys: string[]; note: string } | null {
  const roles = ed.preview?.roles ?? {};
  const bindings = (ed.preview?.bindings?.parts ?? {}) as Record<string, { solids?: string[] }>;
  if (!solids.length) return null;
  const solidsOf = (aliases: unknown): string[] => {
    const list = typeof aliases === "string" ? [aliases] : Array.isArray(aliases) ? (aliases as string[]) : [];
    const out: string[] = [];
    for (const a of list) {
      const g = doc.groups.find((x) => x.name === a);
      for (const m of g ? g.members : [a]) out.push(...(bindings[m]?.solids ?? []));
    }
    return out;
  };
  const notes: string[] = [];
  let present = new Set(solids.map((x) => x.key));
  const stateId = ed.spec.state || (ed.spec.form && FORMS[ed.spec.form]?.container === "operation" ? "assembled" : null);
  const chain: typeof doc.states = [];
  let st = doc.states.find((x) => x.id === stateId);
  const seen = new Set<string>();
  while (st && !seen.has(String(st.id))) {
    seen.add(String(st.id));
    chain.unshift(st);
    st = st.from ? doc.states.find((x) => x.id === st!.from) : undefined;
  }
  for (const c of chain) {
    if (c.present && c.present !== "*") {
      present = new Set(solidsOf(c.present));
      notes.push(`state ${c.id}: only its present parts`);
    }
    if (c.remove) {
      const rm = solidsOf(c.remove);
      rm.forEach((k) => present.delete(k));
      if (rm.length) notes.push(`state ${c.id}: removes ${rm.length} solid(s)`);
    }
  }
  // as long as the form is not complete the server has not said which solids the roles are: what was picked itself counts then
  const of = (role: string): string[] => {
    const now = ed.spec.parts[role];
    return roles[role] ?? (Array.isArray(now) ? [...new Set(now.flatMap(solidsOfRef))] : []);
  };
  const mover = roleKey === "against" ? of("parts") : [...of("moving"), ...of("parts")];
  mover.forEach((k) => present.delete(k));
  of("exclude").forEach((k) => present.delete(k));
  notes.unshift(`${mover.length} moving/measured solid(s) and ${of("exclude").length} excluded solid(s) left out`);
  return { keys: [...present], note: notes.join("; ") };
}

/** Hover highlight of what a star role covers (display only). */
export function setStarHighlight(keys: string[] | null): void {
  const s = useStore.getState();
  const pv = s.preview;
  if (!pv) return;
  const base = pv.highlights.filter((h) => !(h as { _star?: boolean })._star);
  const extra = (keys ?? []).map((k) => ({ solid: k, role: "obstacle" as const, _star: true }));
  setPreview({ ...pv, highlights: [...base, ...extra], focus: keys && pv.focus ? [...new Set([...pv.focus, ...keys])] : pv.focus });
}

export function clearFocus(): void {
  if (get().editor) return;
  set({ focused: null });
  setPreview(null);
}

export function frameEditor(): void {
  const ed = get().editor;
  if (!ed) return;
  const keys = Object.values(ed.preview?.roles ?? {}).flat();
  if (keys.length) fitKeys(keys);
}

// ------------------------------------------------------------------------------------------------ runs

/** Run the MotionCheck project (and the DFMA sidecar when present) with results kept in the project's results/. */
export async function runVerification(opts: { inputs?: Record<string, string>; baseline?: string | null } = {}): Promise<void> {
  if (refused("project check")) return;
  const doc = get().doc;
  if (!doc) return runProjectCheck();
  const s = useStore.getState();
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..*/, "Z");
  const dir = doc.path.replace(/[^/]+$/, "") + "results/";
  const inputs = { ...s.runOptions.inputs, ...(opts.inputs ?? {}) };
  const baseline = opts.baseline !== undefined ? opts.baseline : s.runOptions.baseline;
  await startJob({
    kind: "project_check",
    project: doc.path,
    out: `${dir}${stamp}-motioncheck.json`,
    ...(Object.keys(inputs).length ? { inputs } : {}),
    ...(baseline ? { baseline } : {}),
    ...(s.runOptions.no_tolerance ? { no_tolerance: true } : {}),
  });
  // P12-E4: verification is MotionCheck only. The quarantined DFMA engine is never part of it; its uncertified
  // diagnostics run from the Fasteners panel (Run diagnostics).
}

/** "Save and run" of a form: nothing is saved when nothing can run. */
export async function saveAndRun(): Promise<void> {
  if (refused("project check")) return;
  const path = get().doc?.path;
  if (!(await saveEdit())) return;
  if (get().doc?.path === path) return runVerification();
  // another project is open by now: its checks weren't asked for
  toast("warn", `The checks of ${basename(path ?? "")} were not run: you left the project before the check was saved`, { todo: "Open it again and press Run checks." });
}

export function formTitle(form: FormId): string {
  return FORMS[form]?.title ?? form;
}
