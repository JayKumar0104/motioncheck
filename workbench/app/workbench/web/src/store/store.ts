/**
 * Workbench application store (zustand). Lane U.
 *
 * Holds what is open (model, evidence docs, project, jobs), what is selected, the motion playhead and the viewer
 * settings. The viewer is driven from this state by viewerSync.ts; viewer events come back through handlePick/hover.
 * Nothing here computes a verdict: every verdict string comes from a checker result via the EvidenceDoc (SPEC 0.1).
 */
import { create } from "zustand";
import { api, ApiError } from "../api";
import type {
  EntityRef,
  EvidenceDoc,
  Finding,
  ExampleEntry,
  FaceInfo,
  FsEntry,
  Health,
  Highlight,
  Job,
  JobRequest,
  Marker,
  Measurement,
  ModelInfo,
  Motion,
  PickEvent,
  ProbeSample,
  ProjectSummary,
  SceneState,
  Selection,
  SolidMesh,
  StandardView,
  Vec3,
  Verdict,
} from "../contract";
import { decodeMesh } from "../contract";
import { basename, dirname } from "../format";
import {
  changedSolids,
  chunk,
  compareLocation,
  comparisonFiles,
  currentPoses,
  docModelFiles,
  designName,
  eventInView,
  eventKey,
  type EventKind,
  type EventView,
  filesKey,
  findingHighlights,
  findingMarkers,
  findingSolids,
  findingOf,
  homeEvent,
  initialMotionValue,
  linspace,
  measurePair,
  motionForFinding,
  pairCounterpart,
  sameFiles,
  sceneHidden,
  solidNamer,
  worstEvent,
} from "./logic";
import { advance, clampValue, playStart, stepValue } from "./playback";
import { adjacentMark, timelineMarks } from "./tracks";
import { getViewer, withViewer } from "./viewerHost";

// ------------------------------------------------------------------------------------------------ types

import {sidesOf} from "../workflow/compared";
import {asStale, historical, initialStatus, invalidateRequests, lacksCertificates, loadSnapshot, refreshClaim, sameDoc, shownDoc, verifiedSince} from "../workflow/claims";
import { lastOfAnother, relation, standing, type Relation, type Standing } from "../workflow/trial";
import {previewRun} from "../workflow/preflight";
import { tidyRecent } from "./recent";
import { endedRuns, knownRuns, missingRuns, projectOf, projectWord, putAway, rememberRun, settleRun, type SeenRun } from "./runs";
import {noteHealth, refusal} from "../workflow/viewerOnly";
import {explain, firstToOpen} from "../workflow/journey";
import {FOREIGN_PATH_STATUSES, FRESH_MS, geometryBinding, nextConnection, sameAsk, setServerHome, type Ask, type Binding, type Connection} from "../workflow/product";

export interface LoadedModel {
  key: string;
  files: string[];
  info: ModelInfo;
  meshes: SolidMesh[];
}

export type InspectorTarget =
  | { kind: "none" }
  | { kind: "solid"; key: string }
  | { kind: "face"; solid: string; face_index: number }
  | { kind: "measurement" };

/** What a probe measures the moving solids against (the samples are sampled distances either way). */
export type ProbeAgainst = { mode: "counterpart" } | { mode: "all" } | { mode: "pick"; keys: string[] };

export interface ProbeState {
  status: "running" | "done" | "error";
  done: number;
  total: number;
  samples: ProbeSample[];
  moving: string[];
  against: string[];
  /** How `against` was chosen; "counterpart-fallback" when the pair in view has no counterpart in the model. */
  againstMode: "counterpart" | "counterpart-fallback" | "all" | "pick";
  note?: string;
  truncated?: boolean;
  error?: string;
}

export interface PoseMeasureState {
  status: "running" | "done" | "error";
  value: number;
  motionId: string;
  pair: [string, string];
  measurement?: Measurement;
  error?: string;
}

export type ToastLevel = "info" | "warn" | "error";

export interface Toast {
  id: number;
  level: ToastLevel;
  message: string;
  detail?: string;
  /** Phase 18: what to do about it, in plain words */
  todo?: string;
  action?: { label: string; run: () => void };
}

export interface LogEntry {
  id: number;
  t: number;
  level: ToastLevel;
  message: string;
  detail?: string;
}

export type RecentKind = "step" | "project" | "result" | "comparison";

export interface RecentItem {
  path: string;
  kind: RecentKind;
  at: number;
  /** phase 13: from the server; false when the file no longer exists */
  exists?: boolean;
  readOnly?: boolean;
  /** the design with its verdict, or the project's name: what a person looks for */
  label?: string;
}

export type LeftTab = "assembly" | "project" | "suggest";
/** What the inspector shows. There is no row of tabs: it follows what is selected or opened (ui/right/RightPanel.tsx). */
export type RightTab = "guide" | "findings" | "inspector" | "editor" | "fasteners" | "suggest" | "project";

/** Phase 12: a viewport click routed to the requirement editor instead of the selection. */
export interface PickRequest {
  label: string;
  wantFace: boolean;
  onPick: (e: PickEvent) => void;
  onCancel?: () => void;
}

/** Phase 12: the editor's display-only motion preview (exact rigid transforms, never evidence). */
export interface PreviewState {
  poses: Record<string, import("../contract").Mat4>;
  motion: Motion | null;
  highlights: Highlight[];
  /** phase 13 (A3): the solids a check involves; every other solid is ghosted while this is set (display only) */
  focus?: string[] | null;
  /** phase 13: what the focus shows (a check selected in the list, or the open editor) */
  focusLabel?: string | null;
  /** phase 13: excluded solids, drawn hidden-line faint so an exclusion is visible as a stated assumption */
  excluded?: string[] | null;
  /** phase 13 (A5): set when a check was selected in the list (Escape or a click on empty space clears it) */
  fromCheck?: boolean;
  /** phase 13 (A3): the check's own parts (moving or measured): drawn opaque; its counterparts are drawn half
   * transparent so a part inside a housing stays visible */
  primary?: string[] | null;
  /** the gap measured at exactly the pose that is drawn, and what is asked for (the check builder's preview; no verdict) */
  gap?: { measurement: Measurement; needs: number | null } | null;
  /** the moving parts at the end of the travel, as ghosts */
  ghosts?: { keys: string[]; mat4: import("../contract").Mat4 } | null;
}
export type DockTab = "motion" | "compare" | "jobs" | "log";
export type RevisionView = "after" | "before" | "overlay";

export interface SectionUi {
  enabled: boolean;
  axis: 0 | 1 | 2;
  offset_mm: number;
  flip: boolean;
}

export interface FileDialogRequest {
  title: string;
  kinds: FsEntry["kind"][];
  multi: boolean;
  confirmLabel?: string;
  /** Phase 18: the folder to start in (else the last one used) */
  dir?: string;
  onPick: (paths: string[]) => void;
}

/** One step of the view that can be taken back. Nothing of a project or a result is in it. */
export interface ViewStep {
  what: string;
  hidden: Record<string, true>;
  isolated: string[] | null;
  opacity: Record<string, number>;
}

export interface ContextMenuState {
  x: number;
  y: number;
  solid: string | null;
  face_index: number | null;
}

export interface RunOptions {
  inputs: Record<string, string>;
  baseline: string | null;
  no_tolerance: boolean;
}

export interface Layout {
  leftWidth: number;
  rightWidth: number;
  dockHeight: number;
  leftCollapsed: boolean;
  rightCollapsed: boolean;
  dockCollapsed: boolean;
}

export interface WorkbenchState {
  // server
  health: Health | null;
  healthError: string | null;
  /** Phase 15: "lost" while the server does not answer; "restarted" when a new launch answers (page reloads) */
  connection: Connection;
  examples: ExampleEntry[] | null;
  examplesError: string | null;

  // model
  model: LoadedModel | null;
  modelLoading: string | null;
  hidden: Record<string, true>;
  opacity: Record<string, number>;
  isolated: string[] | null;
  selection: Selection;
  faceInfo: Record<string, FaceInfo | { error: string } | "loading">;
  hoverSolid: string | null;
  cursor: Vec3 | null;

  // evidence
  docs: EvidenceDoc[];
  activeDocPath: string | null;
  docLoading: string | null;
  /** HTML report next to each open result (same name, .html), when one exists on disk. */
  docReports: Record<string, string | null>;
  activeFindingId: string | null;
  scene: SceneState | null;
  highlights: Highlight[];
  markers: Marker[];

  // motion
  activeMotionId: string | null;
  motionValue: number;
  /** Phase 17 (P6): the recorded event the user went to; it holds only while the pose is still that event's. */
  motionEvent: EventKind | null;
  playing: boolean;
  speed: number;
  loop: boolean;
  probes: Record<string, ProbeState>;
  probeAgainst: ProbeAgainst;
  poseMeasure: PoseMeasureState | null;

  // viewer
  /** "lost": the graphics context went away while the view was running; it can be started again */
  viewerStatus: "pending" | "ready" | "unavailable" | "lost";
  viewerError: string | null;
  projection: "perspective" | "orthographic";
  section: SectionUi;
  axes: boolean;
  edges: boolean;
  measureMode: boolean;
  /** what a click in the view takes: a whole part, or one face (Alt always takes a face) */
  selectMode: "part" | "face";
  /** what Undo brings back: hidden, isolated and see-through parts, one entry per step */
  viewUndo: ViewStep[];
  viewRedo: ViewStep[];
  measurePicks: EntityRef[];
  measurement: Measurement | null;
  measuring: boolean;
  mmPerPx: number | null;
  inspector: InspectorTarget;

  // compare
  revisionView: RevisionView;
  /** the result with the comparison, while the earlier one is the shown result ("Before") */
  comparedIn: string | null;
  revisionLoading: boolean;
  overlay: SolidMesh[] | null;
  compareRowId: string | null;

  // project + jobs
  project: ProjectSummary | null;
  /** visual review F11: a check that could not be submitted, shown in the Guide's Check step */
  checkError: { project: string; message: string } | null;
  projectLoading: boolean;
  runOptions: RunOptions;
  jobs: Job[];
  /** Phase 19: runs of this tab whose end nobody saw, since their server ended (store/runs.ts); shown in their own project until they are put away */
  endedRuns: SeenRun[];
  selectedJobId: string | null;

  // ui
  leftTab: LeftTab;
  rightTab: RightTab;
  dockTab: DockTab;
  layout: Layout;
  paletteOpen: boolean;
  fileDialog: FileDialogRequest | null;
  compareDialogOpen: boolean;
  contextMenu: ContextMenuState | null;
  toasts: Toast[];
  log: LogEntry[];
  unreadErrors: number;
  recent: RecentItem[];
  /** a file that was tried after the newest result of the project's own file: named when the project is opened again */
  laterTrial: { project: string; path: string; file: string; verdict: string } | null;
  /** by role: the file that was tried last in place of the project's own, whether a result came of it or not. "Run checks" doesn't use it; the project's page offers to take it over or to forget it */
  tried: Record<string, string>;
  /** STEP files that were opened while a project with another file is open: the user says what they are */
  stepChoice: string[] | null;
  /** the report of a trial was asked for */
  trialExport: boolean;
  findingFilter: { verdicts: Verdict[]; query: string; categories?: import("./findingCategory").FindingCategory[] };
  /** phase 13 (F2): ghost the solids a selected finding does not involve (display only) */
  ghostOthers: boolean;
  /** Phase 18: the parts of an advisory item that was located: shown like a finding's (the others ghosted), and the largest
   * see-through, so that a part inside a closed housing is seen (display only) */
  located: { focus: string[]; primary: string[]; gap?: Measurement | null } | null;
  searchFocusTick: number;

  // phase 12
  pickRequest: PickRequest | null;
  preview: PreviewState | null;
  /** result path -> staleness (I3) */
  stale: Record<string, StaleInfo>;
}

const EMPTY_SEL: Selection = { solids: [], faces: [] };

// ------------------------------------------------------------------------------------------------ persistence

const LS_RECENT = "mc.recent.v1";
const LS_LAYOUT = "mc.layout.v2";
const LS_DIR = "mc.lastdir.v1";

function readLS<T>(key: string, fallback: T): T {
  try {
    const s = localStorage.getItem(key);
    return s ? (JSON.parse(s) as T) : fallback;
  } catch {
    return fallback;
  }
}

function writeLS(key: string, v: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(v));
  } catch {
    /* storage full or disabled: not fatal */
  }
}

export function lastDir(): string | null {
  return readLS<string | null>(LS_DIR, null);
}

export function rememberDir(dir: string): void {
  writeLS(LS_DIR, dir);
}

/**
 * Default frame sizes. DESIGN.md gives left 280 / right 360 / dock 210 and also asks for the viewport to take at least
 * 55% of a 1440x900 window: both hold only with slightly narrower side panels and the dock collapsed to its tab strip
 * until it has something to show (a motion, a comparison, a job), so the defaults are 240 / 312 and a collapsed dock.
 * Open, the dock is 240px (not 210) so the clearance plot keeps a readable height above its four evidence tracks.
 */
export const DEFAULT_LAYOUT: Layout = {
  leftWidth: 236,
  rightWidth: 316,
  dockHeight: 206,
  leftCollapsed: false,
  rightCollapsed: false,
  dockCollapsed: true,
};

// ------------------------------------------------------------------------------------------------ module state

const modelCache = new Map<string, LoadedModel>();
const MODEL_CACHE_MAX = 4;
let loadSeq = 0;
let docSeq = 0;
let projectSeq = 0;
let toastSeq = 0;
let rafId = 0;
let rafLast = 0;
let pollTimer: ReturnType<typeof setTimeout> | null = null;
let healthTimer: ReturnType<typeof setInterval> | null = null;
const autoOpenJobs = new Set<string>();
const seenDoneJobs = new Set<string>();
/** the project that was open when a job of this page was started: a comparison names none itself */
const startedIn = new Map<string, string | null>();
let jobsPrimed = false;
let initDone = false;

/** Where a result says that its STEP files were, and where else they can be: beside the result itself (a shipped example, a result that was moved together with its files).
 * Such a file is taken only when its bytes are the recorded ones. */
const besideResult = new Map<string, { file: string; sha256: string }>();
function rememberFiles(doc: EvidenceDoc): void {
  const at = doc.source.path.replace(/[^/]*$/, "");
  for (const i of [...doc.inputs, ...((doc.comparison?.before?.inputs ?? []) as EvidenceDoc["inputs"]), ...((doc.comparison?.after?.inputs ?? []) as EvidenceDoc["inputs"])])
    if (i.file && i.sha256 && at) besideResult.set(i.file, { file: at + basename(i.file), sha256: i.sha256 });
}
async function loadRecorded(files: string[]): Promise<ModelInfo> {
  try {
    return await api.loadModel(files);
  } catch (e) {
    const other = files.map((f) => besideResult.get(f));
    if (!(e instanceof ApiError) || e.status !== 404 || !other.every((x) => !!x) || other.every((x, i) => x!.file === files[i])) throw e;
    const info = await api.loadModel(other.map((x) => x!.file)).catch(() => null);
    if (!info || !other.every((x, i) => info.files.find((f) => f.slot === i + 1)?.sha256 === x!.sha256)) throw e; // another file of that name is not the one that was checked
    return info;
  }
}
async function fetchModel(files: string[], fresh = false): Promise<LoadedModel> {
  const key = filesKey(files);
  // rc2: the cache is keyed by paths; a file replaced in place has new bytes at the same path, so a fresh load asks the
  // server again (its model id is computed from the bytes)
  if (fresh) modelCache.delete(key);
  const hit = modelCache.get(key);
  if (hit) {
    modelCache.delete(key);
    modelCache.set(key, hit);
    return hit;
  }
  const info = await loadRecorded(files);
  const bundle = await api.mesh(info.model_id);
  const loaded: LoadedModel = { key, files: [...files], info, meshes: bundle.solids.map(decodeMesh) };
  modelCache.set(key, loaded);
  while (modelCache.size > MODEL_CACHE_MAX) modelCache.delete(modelCache.keys().next().value as string);
  return loaded;
}

function errText(e: unknown): { message: string; detail?: string } {
  if (e instanceof ApiError) return { message: e.message, detail: `${e.code}${e.status ? ` (HTTP ${e.status})` : ""}` };
  if (e instanceof Error) return { message: e.message };
  return { message: String(e) };
}

// ------------------------------------------------------------------------------------------------ selectors

/** The result on screen: verdicts, numbers, marks, plot and list of checks all come from it, and the model in the view is the one that it was made for. In the
 * comparison's view of the earlier file that is the earlier result (critic's third look, 1: a PASS stood beside the file that failed). */
export function activeDoc(s: WorkbenchState): EvidenceDoc | null {
  return s.docs.find((d) => d.source.path === s.activeDocPath) ?? null;
}
/** With both files in the view, the one whose verdicts and numbers are shown: named beside them. */
export const bothOf = (s: WorkbenchState): string | null => (s.revisionView === "overlay" && activeDoc(s) ? designName(activeDoc(s)!) : null);
/** The result that holds the comparison on screen: the shown one, or the later one while the earlier is shown. */
export function comparisonDoc(s: WorkbenchState): EvidenceDoc | null {
  const d = s.comparedIn ? (s.docs.find((x) => x.source.path === s.comparedIn) ?? null) : activeDoc(s);
  return d?.comparison ? d : null;
}

export function activeFinding(s: WorkbenchState) {
  const d = activeDoc(s);
  return findingOf(d?.findings, s.activeFindingId);
}

export function activeMotion(s: WorkbenchState): Motion | null {
  const d = activeDoc(s);
  return d?.motions.find((m) => m.id === s.activeMotionId) ?? null;
}

let keysMemo: { model: LoadedModel | null; keys: string[]; set: Set<string> } = {
  model: null,
  keys: [],
  set: new Set(),
};
export function solidKeys(s: WorkbenchState): { keys: string[]; set: Set<string> } {
  if (keysMemo.model !== s.model) {
    const keys = s.model?.info.solids.map((x) => x.key) ?? [];
    keysMemo = { model: s.model, keys, set: new Set(keys) };
  }
  return keysMemo;
}

let hiddenMemo: { model: unknown; hidden: unknown; scene: unknown; set: Set<string> } = {
  model: null,
  hidden: null,
  scene: null,
  set: new Set(),
};
/** Solids not drawn: hidden by the user, or absent from the finding's evaluation state. */
export function effectiveHidden(s: WorkbenchState): Set<string> {
  if (hiddenMemo.model !== s.model || hiddenMemo.hidden !== s.hidden || hiddenMemo.scene !== s.scene) {
    const set = sceneHidden(s.scene, solidKeys(s).keys);
    for (const k of Object.keys(s.hidden)) set.add(k);
    hiddenMemo = { model: s.model, hidden: s.hidden, scene: s.scene, set };
  }
  return hiddenMemo.set;
}

export function sceneHiddenSet(s: WorkbenchState): Set<string> {
  return sceneHidden(s.scene, solidKeys(s).keys);
}

export function posesNow(s: WorkbenchState) {
  return currentPoses(activeMotion(s), activeMotion(s) ? s.motionValue : null, s.scene);
}

export function selectedSolids(s: WorkbenchState): string[] {
  const out = new Set<string>(s.selection.solids);
  for (const f of s.selection.faces) out.add(f.solid);
  return [...out];
}

/** The recorded event on screen (P6): the one source of the highlighted pair, the counterpart, the marker and the pair
 * that Measure at pose measures. */
export function viewedEvent(s: WorkbenchState): EventView | null {
  return eventInView(activeFinding(s), activeMotion(s), s.motionValue, s.motionEvent);
}

/** Phase 17 (P7): probes belong to one snapshot of a result. The same path with other bytes is another document. */
export function probeKey(doc: EvidenceDoc | null, motionId: string): string {
  return `${doc?.source.path ?? ""}@${doc?.source.sha256 ?? ""}::${motionId}`;
}

export const faceKey = (solid: string, face: number) => `${solid}#${face}`;

// ------------------------------------------------------------------------------------------------ store

export const useStore = create<WorkbenchState>()(() => ({
  health: null,
  healthError: null,
  connection: "ok",
  examples: null,
  examplesError: null,

  model: null,
  modelLoading: null,
  hidden: {},
  opacity: {},
  isolated: null,
  selection: EMPTY_SEL,
  faceInfo: {},
  hoverSolid: null,
  cursor: null,

  docs: [],
  activeDocPath: null,
  docLoading: null,
  docReports: {},
  activeFindingId: null,
  scene: null,
  highlights: [],
  markers: [],

  activeMotionId: null,
  motionValue: 0,
  motionEvent: null,
  playing: false,
  speed: 1,
  loop: false,
  probes: {},
  probeAgainst: { mode: "counterpart" },
  poseMeasure: null,

  viewerStatus: "pending",
  viewerError: null,
  projection: "perspective",
  section: { enabled: false, axis: 0, offset_mm: 0, flip: false },
  axes: false, // the cube shows the directions; the lines through the model are one click away
  edges: true,
  measureMode: false,
  selectMode: "part",
  viewUndo: [],
  viewRedo: [],
  measurePicks: [],
  measurement: null,
  measuring: false,
  mmPerPx: null,
  inspector: { kind: "none" },

  revisionView: "after", comparedIn: null,
  revisionLoading: false,
  overlay: null,
  compareRowId: null,

  checkError: null,
  project: null,
  projectLoading: false,
  runOptions: { inputs: {}, baseline: null, no_tolerance: false },
  jobs: [],
  endedRuns: [],
  selectedJobId: null,

  leftTab: "assembly",
  rightTab: "guide",
  dockTab: "motion",
  layout: { ...DEFAULT_LAYOUT, ...readLS<Partial<Layout>>(LS_LAYOUT, {}) },
  paletteOpen: false,
  fileDialog: null,
  compareDialogOpen: false,
  contextMenu: null,
  toasts: [],
  log: [],
  unreadErrors: 0,
  recent: readLS<RecentItem[]>(LS_RECENT, []),
  laterTrial: null,
  tried: {},
  stepChoice: null,
  trialExport: false,
  findingFilter: { verdicts: [], query: "" },
  ghostOthers: true, // Phase 19: not remembered: switched off for one look, it hid later findings behind the housing without a hint
  located: null,
  searchFocusTick: 0,

  pickRequest: null,
  preview: null,
  stale: {},
}));

const set = useStore.setState;
const get = useStore.getState;

// ------------------------------------------------------------------------------------------------ notifications

export function log(level: ToastLevel, message: string, detail?: string): void {
  const entry: LogEntry = { id: ++toastSeq, t: Date.now() / 1000, level, message, detail };
  set((s) => ({
    log: [...s.log.slice(-499), entry],
    unreadErrors: level === "error" && s.dockTab !== "log" ? s.unreadErrors + 1 : s.unreadErrors,
  }));
}

export function toast(
  level: ToastLevel,
  message: string,
  opts: { detail?: string; todo?: string; action?: Toast["action"] } = {},
): void {
  const t: Toast = { id: ++toastSeq, level, message, ...opts };
  set((s) => ({ toasts: [...s.toasts.slice(-3), t] }));
  log(level, message, [opts.todo, opts.detail].filter(Boolean).join("\n") || undefined);
  const ms = level === "error" ? 12000 : opts.action ? 10000 : 5000;
  setTimeout(() => dismissToast(t.id), ms);
}

export function dismissToast(id: number): void {
  set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) }));
}

/** API and engine errors: a toast plus a Log entry. Never shown as a result. Phase 18: said once, with what to do about it;
 * the server's full text and its code are in the Log. */
export function reportError(context: string, e: unknown): void {
  const { message, detail } = errText(e);
  const { what, todo } = explain(message, e instanceof ApiError ? e.code : undefined);
  toast("error", `${context}: ${what}`, todo ? { todo } : undefined); // a code like "bad_request (HTTP 400)" tells the user nothing: it is in the Log
  if (what !== message || detail) log("info", `The server's own words: ${message}`, detail);
}

function viewerError(msg: string): void {
  log("error", `Viewer: ${msg}`);
}

export function addRecent(path: string, kind: RecentKind, label?: string): void {
  const all: RecentItem[] = [{ path, kind, at: Date.now(), exists: true, ...(label ? { label } : {}) }, ...get().recent.filter((r) => r.path !== path)];
  const lines = tidyRecent(all), recent = lines.slice(0, 14);
  set({ recent });
  writeLS(LS_RECENT, recent);
  // phase 13: the server keeps the list too (it survives a browser change and knows which files still exist)
  void api.recentAdd(path, kind).catch(() => undefined);
  for (const r of all) if (!lines.includes(r)) void api.recentClear(r.path).catch(() => undefined); // it holds 30: forty runs would push the project out there, too
}

export function clearRecent(): void {
  set({ recent: [] });
  writeLS(LS_RECENT, []);
  void api.recentClear().catch(() => undefined);
}

/** phase 13: merge the server's recent list (with existence flags) into the browser's. */
export async function loadServerRecent(): Promise<void> {
  try {
    const r = await api.recent();
    const byPath = new Map(get().recent.map((x) => [x.path, x]));
    const merged: RecentItem[] = r.items.map((x) => ({
      path: x.path,
      kind: (x.kind as RecentKind) || byPath.get(x.path)?.kind || "project",
      at: Date.parse(x.at) || byPath.get(x.path)?.at || 0,
      exists: x.exists,
      label: byPath.get(x.path)?.label,
      readOnly: x.read_only,
    }));
    for (const x of get().recent) if (!merged.some((m) => m.path === x.path)) merged.push(x);
    set({ recent: tidyRecent(merged).slice(0, 14) });
  } catch {
    /* older server or offline: keep the browser's list */
  }
}

// ------------------------------------------------------------------------------------------------ init / server

export function initApp(): void {
  if (initDone) return;
  initDone = true;
  void loadServerRecent();
  void refreshHealth();
  void loadExamples();
  void refreshJobs();
  healthTimer = setInterval(() => void refreshHealth(), 5000);
  setInterval(() => void revalidateOpen(), 4000);
  setInterval(() => settleDocs(), 1000);
  // Phase 18: a reload of the page reopens what was open (each result is judged again), as after a server restart
  if (typeof window !== "undefined") window.addEventListener("pagehide", saveSession);
  if (typeof document !== "undefined")
  {
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refreshStale(); // back from hidden: freshness unknown until re-claimed (shown as pending)
    });
    // a suspended page runs no clock: what it shows then may not depend on one (audit of rc3)
    document.addEventListener("freeze", pageSuspended);
    document.addEventListener("resume", pageResumed);
    if (typeof window !== "undefined") window.addEventListener("pageshow", (e) => { if ((e as PageTransitionEvent).persisted) pageResumed(); });
  }
  void restoreSession();
}

/** The browser suspends the page: nothing guaranteed stays in the picture that it keeps. */
export function pageSuspended(): void {
  markUnverified("This tab was suspended: the result is looked at again when it goes on");
}
/** It goes on: nothing is known until the server has answered again. */
export function pageResumed(): void {
  refreshStale();
}

export function disposeApp(): void {
  if (healthTimer) clearInterval(healthTimer);
  if (pollTimer) clearTimeout(pollTimer);
}

// ---- Phase 15: reconnect. While the server does not answer, every open result is shown as not re-verified (never as
// current); when it answers again it is re-claimed. A restarted server (new launch: new start time, new session
// token) cannot be talked to with this page's token: the open files are remembered for this tab, the page reloads,
// and each file is reopened and judged afresh by the new server.
let serverStarted: number | null = null;
let fastTimer: ReturnType<typeof setTimeout> | null = null;
const SS_SESSION = "mc.session.v1";

function markUnverified(why: string): void {
  invalidateRequests(); // Phase 18: an answer that was still on its way says nothing about now
  set((s) => ({
    stale: Object.fromEntries(
      s.docs.map((d) => [
        d.source.path,
        { ...asStale({ status: "unavailable", reasons: [why] }), verifiedAt: verifiedSince(d.source.path) },
      ]),
    ),
  }));
}

export function saveSession(): void {
  const s = get();
  try {
    if (!s.project && !s.model && !s.docs.length) return sessionStorage.removeItem(SS_SESSION);
    sessionStorage.setItem(SS_SESSION, JSON.stringify({
      project: s.project?.path ?? null, model: s.model?.files ?? null, docs: s.docs.map((d) => d.source.path),
      active: s.activeDocPath ?? null, at: Date.now(), restart: s.connection === "restarted",
    }));
  } catch { /* storage unavailable: nothing is restored */ }
}

async function restoreSession(): Promise<void> {
  let saved: { project: string | null; model: string[] | null; docs: string[]; active: string | null; at: number; restart?: boolean };
  try {
    const raw = sessionStorage.getItem(SS_SESSION);
    sessionStorage.removeItem(SS_SESSION);
    if (!raw) return;
    saved = JSON.parse(raw);
  } catch {
    return;
  }
  if (!saved || Date.now() - saved.at > 30 * 60 * 1000) return;
  log("info", saved.restart
    ? "Server restarted: reopening the files that were open; every result is judged again by the new server"
    : "Page reloaded: reopening the files that were open; every result is judged again");
  if (saved.model?.length) await openStep(saved.model);
  if (saved.project) await openProject(saved.project);
  for (const p of saved.docs ?? []) await openEvidence(p, { quiet: true });
  if (saved.active && get().docs.some((d) => d.source.path === saved.active)) await setActiveDoc(saved.active);
}

function serverRestarted(): void {
  if (get().connection === "restarted") return;
  set({ connection: "restarted" });
  markUnverified("The server was restarted: this result is reopened and judged again after the reload");
  saveSession();
  setTimeout(() => window.location.reload(), 1200);
}

export async function refreshHealth(): Promise<void> {
  if (fastTimer) {
    clearTimeout(fastTimer);
    fastTimer = null;
  }
  try {
    const health = await api.health();
    const started = (health as { started_at?: number }).started_at ?? null;
    if (started != null && nextConnection(serverStarted, { ok: true, startedAt: started }) === "restarted")
      return serverRestarted();
    const wasLost = get().connection === "lost";
    if (started != null) serverStarted = started;
    setServerHome((health as { home?: string }).home);
    set({ health, healthError: null, connection: "ok" });
    if (wasLost) {
      log("info", "Reconnected to the same server: re-checking every open result");
      refreshStale();
      void refreshJobs();
    }
  } catch (e) {
    const code = e instanceof ApiError ? e.code : "network";
    if (serverStarted != null && nextConnection(serverStarted, { ok: false, code }) === "restarted")
      return serverRestarted();
    if (get().connection !== "lost")
      markUnverified("Server connection lost: this result is not re-verified until the server answers again");
    set({ healthError: errText(e).message, connection: "lost" });
    fastTimer = setTimeout(() => void refreshHealth(), 2000);
  }
}

// ---- Phase 15: unsaved edits are not left behind silently. The shell registers the question (Workbench.tsx).
let leaveGuard: (what: string) => boolean = () => true;
export function setLeaveGuard(fn: (what: string) => boolean): void {
  leaveGuard = fn;
}
export function mayLeave(what: string): boolean {
  return leaveGuard(what);
}

export async function loadExamples(): Promise<void> {
  try {
    const examples = await api.examples();
    set({ examples, examplesError: null });
  } catch (e) {
    set({ examples: [], examplesError: errText(e).message });
  }
}

// ------------------------------------------------------------------------------------------------ layout

export function setLayout(patch: Partial<Layout>): void {
  const layout = { ...get().layout, ...patch };
  set({ layout });
  writeLS(LS_LAYOUT, layout);
}

export function setDockTab(tab: DockTab): void {
  set((s) => ({
    dockTab: tab,
    unreadErrors: tab === "log" ? 0 : s.unreadErrors,
    layout: s.layout.dockCollapsed ? { ...s.layout, dockCollapsed: false } : s.layout,
  }));
  // jobs can be started outside this page (another tab, a script): the server's list is the truth
  if (tab === "jobs") void refreshJobs();
}

export function setRightTab(tab: RightTab): void {
  set((s) => ({ rightTab: tab, layout: s.layout.rightCollapsed ? { ...s.layout, rightCollapsed: false } : s.layout }));
}

export function setLeftTab(tab: LeftTab): void {
  set((s) => ({ leftTab: tab, layout: s.layout.leftCollapsed ? { ...s.layout, leftCollapsed: false } : s.layout }));
}

export function focusSearch(): void {
  setLeftTab("assembly");
  set((s) => ({ searchFocusTick: s.searchFocusTick + 1 }));
}

// ------------------------------------------------------------------------------------------------ model

/** Load STEP files as the main model. Returns false on error (already reported). `wanted` (Phase 17, P7): asked again when
 * the model arrives; a model for a result that is no longer selected is dropped, not shown under the selected one. */
async function loadModelFiles(files: string[], label?: string, fresh = false, wanted?: () => boolean): Promise<boolean> {
  const seq = ++loadSeq;
  set({ modelLoading: label ?? files.map(basename).join(", ") });
  try {
    const m = await fetchModel(files, fresh);
    if (seq !== loadSeq) return false;
    if (wanted && !wanted()) {
      set({ modelLoading: null });
      return false;
    }
    setModel(m);
    return true;
  } catch (e) {
    if (seq === loadSeq) set({ modelLoading: null });
    reportError(`Could not load ${files.map(basename).join(", ")}`, e);
    return false;
  }
}

function setModel(m: LoadedModel): void {
  const bbox = m.info.bbox_mm;
  const sec = get().section;
  set({
    model: m,
    modelLoading: null,
    hidden: {},
    opacity: {},
    isolated: null,
    viewUndo: [],
    viewRedo: [],
    selection: EMPTY_SEL,
    faceInfo: {},
    measurePicks: [],
    measurement: null,
    inspector: { kind: "none" },
    section: { ...sec, offset_mm: bbox ? (bbox[sec.axis] + bbox[sec.axis + 3]) / 2 : 0 },
  });
  if (m.info.warnings?.length)
    log("warn", `Model loaded with ${m.info.warnings.length} warning(s)`, m.info.warnings.join("\n"));
}

/** Open STEP files. A model never comes under the verdict, the checks and the plot of another design (second cold user, 3): with a project open, a file that is
 * not its own is either looked at by itself, which leaves the project, or checked as a revision, and only the user knows which. A file of the project itself
 * is read again. */
export async function openStep(paths: string[], opts: { alone?: boolean } = {}): Promise<void> {
  if (!paths.length) return;
  const s = get(), own = s.project?.inputs.map((i) => i.file) ?? [];
  if (s.project && !sameFiles(paths, own)) {
    if (!opts.alone) return set({ stepChoice: paths });
    if (!closeProject()) return;
  }
  if (!get().project) clearDocument(null);
  else if (activeDoc(get()) && !sameFiles(paths, docModelFiles(activeDoc(get())!))) {
    // the result on screen is of a trial: a result of this very file takes its place, or none
    const mine = [...get().docs].reverse().find((d) => sameFiles(paths, docModelFiles(d)));
    set({ activeDocPath: mine?.source.path ?? null, revisionView: "after", comparedIn: null, overlay: null, compareRowId: null });
  }
  modelCache.delete(filesKey(paths)); // An explicit reopen must not recycle a changed STEP.
  const ok = await loadModelFiles(paths);
  if (ok) {
    for (const p of paths) addRecent(p, "step");
    clearFindingState();
    setLeftTab("assembly");
  }
}

const samePath = (a: string, b: string) => a.replace(/^\/private(?=\/(tmp|var)\/)/, "") === b.replace(/^\/private(?=\/(tmp|var)\/)/, "");

/** Another project (or none) comes on the screen: nothing of the former document stays. Not its files, results and verdicts, not the plot, the stage, hidden or
 * faded parts, the selection, a cut or a measurement, not the options of the next run; and no answer for it that is still on its way. Results of the
 * project that is opened stay: they belong to it. `files`: its STEP files; a model of exactly these is kept, too. */
export function clearDocument(project: string | null = null, files: string[] = []): void {
  ++docSeq;
  stopPlayback();
  const s = get();
  const docs = project ? s.docs.filter((d) => d.project?.file && samePath(d.project.file, project)) : [];
  const active = docs.some((d) => d.source.path === s.activeDocPath) ? s.activeDocPath : null;
  const keepModel = !!s.model && ((active !== null && docBinding(s).ok) || sameFiles(files, s.model.files));
  if (!keepModel) closeModel();
  else if (!active) clearFindingState();
  set((n) => ({
    docs, activeDocPath: active, docLoading: null, stale: Object.fromEntries(Object.entries(n.stale).filter(([p]) => docs.some((d) => d.source.path === p))),
    ...(active ? {} : { hidden: {}, opacity: {}, isolated: null, viewUndo: [], viewRedo: [], selection: EMPTY_SEL, overlay: null, compareRowId: null, revisionView: "after" as const, comparedIn: null, probes: {}, dockTab: "motion" as const, inspector: { kind: "none" as const } }),
    laterTrial: null, tried: {}, stepChoice: null, trialExport: false,
    preview: null, pickRequest: null, measureMode: false, measurePicks: [], checkError: null, contextMenu: null, selectMode: "part", ghostOthers: true,
    section: { ...n.section, enabled: false }, findingFilter: { verdicts: [], categories: [], query: "" },
    runOptions: { inputs: {}, baseline: null, no_tolerance: false },
  }));
}

export function closeModel(): void {
  ++loadSeq;
  set({
    model: null,
    modelLoading: null,
    hidden: {},
    opacity: {},
    isolated: null,
    viewUndo: [],
    viewRedo: [],
    selection: EMPTY_SEL,
    measurement: null,
    measurePicks: [],
    overlay: null,
  });
  clearFindingState();
}

// ------------------------------------------------------------------------------------------------ evidence

export async function openEvidence(path: string, opts: { quiet?: boolean } = {}): Promise<EvidenceDoc | null> {
  const seq = ++docSeq;
  set(s => ({ docLoading: basename(path), stale: { ...s.stale, [path]: asStale() } }));
  let doc: EvidenceDoc;
  try {
    doc = await loadSnapshot(path, get().project?.path ?? null);
  } catch (e) {
    if (seq === docSeq) set(s => ({ docLoading: null, stale: { ...s.stale, [path]: asStale({status:"unavailable", reasons:[String(e)]}) } }));
    reportError(`Could not open ${basename(path)}`, e);
    return null;
  }
  if (seq !== docSeq) return null;
  // a result that the user opens and that is of another project, about another file: the open project is left, so that its checks and its model never stand beside
  // a foreign verdict. A copy of this project's own result (from another machine) stays with it.
  const at = get().project;
  if (!opts.quiet && at && doc.findings?.length && doc.project?.file && !samePath(doc.project.file, at.path) && doc.inputs?.length && !doc.inputs.some((i) => !!i.sha256 && Object.values(at.input_sha256 ?? {}).includes(i.sha256)) && !doc.inputs.some((i) => at.inputs.some((p) => p.file && samePath(p.file, i.file)))) {
    if (!closeProject()) return set({ docLoading: null }), null;
    clearDocument(null);
  }
  const key = doc.source?.path || path;
  if (!doc.source) doc.source = { path, sha256: "", kind: "unknown" };
  set((s) => ({
    docs: [...s.docs.filter((d) => d.source.path !== key), doc],
    stale: {...s.stale, [key]: asStale(initialStatus(doc, s.project?.path ?? null))},
    activeDocPath: key,
    docLoading: null,
    revisionView: "after", comparedIn: null,
    overlay: null,
    compareRowId: null,
    // lane Q D2: a category filter chosen on another result must not silently hide this result's findings
    findingFilter: { ...s.findingFilter, categories: [] },
  }));
  if (!get().stale[key]?.assessment) void checkStale(key);
  clearFindingState();
  addRecent(path, doc.comparison && !doc.findings.length ? "comparison" : "result", doc.verdict?.overall ? `${designName(doc)}: ${doc.verdict.overall}, as recorded` : undefined);
  // Phase 18: a result that opens by itself (a finished run, the newest one of a project) leaves a form that is being filled in
  if (get().rightTab !== "guide" && !(opts.quiet && get().rightTab === "editor")) setRightTab("findings");
  if (doc.comparison && !doc.findings.length) setDockTab("compare");
  if (doc.unsupported?.length && !opts.quiet)
    toast(
      "warn",
      `${basename(path)}: ${doc.unsupported.length} unsupported item(s) — shown in Findings with their codes`,
    );
  void findSiblingReport(key);
  const pf = doc.project?.file;
  if (pf && !get().project && !get().projectLoading) void openProject(pf, { fromResult: true });
  await ensureDocModel(doc);
  return doc;
}

/** Look for `<result>.html` next to the result (written by `motioncheck report` or a check run). */
async function findSiblingReport(path: string): Promise<void> {
  const html = path.replace(/\.json$/i, ".html");
  if (html === path) return;
  try {
    const dir = path.slice(0, Math.max(1, path.lastIndexOf("/")));
    const l = await api.fsList(dir);
    const hit = l.entries.some((e) => e.path === html || (e.kind === "html" && e.name === basename(html)));
    set((s) => ({ docReports: { ...s.docReports, [path]: hit ? html : null } }));
  } catch {
    set((s) => ({ docReports: { ...s.docReports, [path]: null } }));
  }
}

async function ensureDocModel(doc: EvidenceDoc): Promise<void> {
  const files = docModelFiles(doc);
  if (!files.length) return;
  rememberFiles(doc);
  const m = get().model;
  const wanted = () => activeDoc(get()) === doc;
  if (sameFiles(files, m?.files)) {
    // rc2 (review W2): same paths are not the same geometry. Reload when the loaded digests are not the result's.
    if ((doc.comparison && !doc.findings.length) || geometryBinding(m!.info, doc.inputs, false).ok) return;
    await loadModelFiles(files, undefined, true, wanted);
    return;
  }
  await loadModelFiles(files, undefined, false, wanted);
}

/** rc2: the binding between the loaded model and the active result: slot, digest and (for results produced here)
 * path. Results produced elsewhere (imported, altered, …) record another machine's paths: digest only, labelled. */
export function docBinding(s: WorkbenchState, doc: EvidenceDoc | null = activeDoc(s)): Binding {
  if (!doc) return { ok: false, reason: "No result is selected." };
  // a comparison file alone has no geometry of its own; a run that holds one is bound to its own files like every other (Phase 19: until then it passed for any
  // model, because the view of the earlier file showed it beside that one)
  if (doc.comparison && !doc.findings.length) return { ok: true, reason: null };
  const st = s.stale[doc.source.path]?.assessment?.status;
  return geometryBinding(s.model?.info ?? null, doc.inputs, !(st && FOREIGN_PATH_STATUSES.includes(st)));
}

/** How the shown result stands to the file that the project holds (workflow/trial.ts). */
export function shownRelation(s: WorkbenchState): Relation | null {
  return relation(activeDoc(s), s.project);
}
/** What the shown result is beside the project's own file: a trial, one whose file was taken over since, or neither. */
export function shownStanding(s: WorkbenchState): Standing {
  const doc = activeDoc(s);
  return doc ? standing(shownRelation(s), s.stale[doc.source.path]?.assessment?.status) : null;
}
/** Is the model in the view the one that this result was made for? Without a model nothing stands beside a verdict. */
export function fitsView(s: WorkbenchState, doc: EvidenceDoc | null = activeDoc(s)): boolean {
  if (!doc || !s.model) return true;
  if (!doc.comparison || doc.findings.length) return docBinding(s, doc).ok;
  const files = docModelFiles(doc);
  return !files.length || sameFiles(files, s.model.files);
}
export const viewFits = (s: WorkbenchState): boolean => fitsView(s);
/** The model of the shown result, back into the view. */
export function showItsModel(): void {
  const doc = activeDoc(get());
  if (!doc) return;
  set({ revisionView: "after", comparedIn: null, overlay: null });
  void ensureDocModel(doc);
}

/** rc2: the binding for components: primitive selectors only (a new object per render would loop). */
export function useBinding(): Binding {
  const ok = useStore((s) => docBinding(s).ok);
  const reason = useStore((s) => docBinding(s).reason);
  const byDigestOnly = useStore((s) => !!docBinding(s).byDigestOnly);
  return { ok, reason, byDigestOnly };
}

/** rc2: before a geometry operation for the active result: re-check its claim, reload the model if its bytes are not
 * the result's (a fresh load), and answer the binding. A reason means: do not run the operation. */
export async function bindGeometry(): Promise<string | null> {
  const doc = activeDoc(get());
  if (!doc) return "No result is selected.";
  await revalidateOpen(true);
  if (!docBinding(get(), doc).ok) await ensureDocModel(doc);
  if (activeDoc(get()) !== doc) return "The selected result changed.";
  const b = docBinding(get(), doc);
  return b.ok ? null : b.reason;
}

// ---- rc2 (review W3): open results are re-claimed every few seconds while the page is visible and the server answers,
// quietly (the shown state stays until the answer), one round at a time; a newer answer always supersedes an older.
/** When the question that is still open was asked, by the clock that nobody can set. An answer that takes longer than a confirmation counts cannot confirm anything: then it is asked again,
 * and an answer that comes after all is dropped (claims.ts, `generation`). Before, one lost answer ended the asking. */
let revalSince: number | null = null;
export async function revalidateOpen(force = false): Promise<void> {
  if ((revalSince !== null && performance.now() - revalSince <= FRESH_MS) || get().connection !== "ok") return;
  if (!force && typeof document !== "undefined" && document.hidden) return;
  const since = (revalSince = performance.now());
  try {
    const project = get().project?.path ?? null;
    await Promise.all(
      get().docs.map((doc) =>
        refreshClaim(
          doc,
          project,
          (info) => {
            if ((get().project?.path ?? null) === project && get().docs.some((d) => sameDoc(d, doc)))
              set((st) => ({ stale: { ...st.stale, [doc.source.path]: info } }));
          },
          { quiet: true },
        ),
      ),
    );
  } finally {
    if (revalSince === since) revalSince = null;
  }
}

/** Phase 18: whatever changes what is known of a result changes, in the same step, which of its documents is shown. */
useStore.subscribe((s, before) => {
  if (s.health !== before.health) noteHealth(s.health);
  if (s.stale === before.stale && s.docs === before.docs && s.connection === before.connection) return;
  const docs = settleDocs();
  for (const d of docs) if (lacksCertificates(d, s.stale[d.source.path])) void withCertificates(d);
});
/** Also called by a clock: a confirmation ages without any change here. */
export function settleDocs(): EvidenceDoc[] {
  const s = get();
  const docs = s.docs.map((d) => shownDoc(d, s.stale[d.source.path], s.connection));
  if (docs.some((d, i) => d !== s.docs[i])) set({ docs });
  return docs;
}
const asking = new Set<string>();
async function withCertificates(doc: EvidenceDoc): Promise<void> {
  const { path } = doc.source;
  if (asking.has(path)) return;
  asking.add(path);
  try {
    const project = get().project?.path ?? null;
    const now = await loadSnapshot(path, project);
    if ((get().project?.path ?? null) === project && get().docs.some((d) => sameDoc(d, now)))
      set((s) => ({ docs: s.docs.map((d) => (sameDoc(d, now) ? now : d)), stale: { ...s.stale, [path]: asStale(initialStatus(now, project)) } }));
  } catch {
    // the claim is asked for again anyway; until then nothing is certified
  } finally {
    asking.delete(path);
  }
}

export const openComparison = (path: string) => openEvidence(path);

export async function setActiveDoc(path: string): Promise<void> {
  const doc = get().docs.find((d) => d.source.path === path);
  if (!doc) return;
  set((s) => ({
    activeDocPath: path,
    revisionView: "after", comparedIn: null,
    overlay: null,
    compareRowId: null,
    findingFilter: { ...s.findingFilter, categories: [] },   // lane Q D2
  }));
  void checkStale(path);
  clearFindingState();
  await ensureDocModel(doc);
}

export function closeDoc(path: string): void {
  const docs = get().docs.filter((d) => d.source.path !== path);
  const wasActive = get().activeDocPath === path;
  if (get().comparedIn === path) set({ comparedIn: null, revisionView: "after" }); // the comparison is gone: its earlier side is a result like any other
  set({ docs, activeDocPath: wasActive ? (docs[docs.length - 1]?.source.path ?? null) : get().activeDocPath });
  if (wasActive) {
    clearFindingState();
    set({ overlay: null, compareRowId: null });
  }
}

export function setGhostOthers(on: boolean): void {
  set({ ghostOthers: on });
}

export function setFindingFilter(patch: Partial<WorkbenchState["findingFilter"]>): void {
  set((s) => ({ findingFilter: { ...s.findingFilter, ...patch } }));
}

export function clearFindingState(): void {
  stopPlayback();
  set({
    activeFindingId: null,
    scene: null,
    highlights: [],
    markers: [],
    located: null,
    activeMotionId: null,
    motionEvent: null,
    measurement: null,
    poseMeasure: null,
    compareRowId: null,
  });
}

/** Phase 17 (P6): highlights and markers of a finding for the event in view, on the result's own geometry only. */
function eventOverlays(s: WorkbenchState, f: Finding, motion: Motion | null, view: EventView | null) {
  if (!docBinding(s).ok) return { highlights: [], markers: [] };
  return {
    highlights: findingHighlights(f, motion, s.model ? solidKeys(s).set : null, view),
    markers: findingMarkers(f, motion, view, solidNamer(s.model?.info.solids)),
  };
}

/** DESIGN "Navigation from findings". */
export function selectFinding(id: string, opts: { frame?: boolean } = {}): void {
  const s = get();
  const doc = activeDoc(s);
  const f = findingOf(doc?.findings, id);
  if (!doc || !f) return;
  stopPlayback();
  const motion = motionForFinding(doc, f);
  const scene = motion?.state ?? f.state ?? null;
  const keys = s.model ? solidKeys(s).set : null;
  // rc2: overlays (highlights, markers) are drawn only on the result's own geometry; otherwise the model is reloaded
  // if its bytes changed, and the finding is selected again when that is done
  const bound = docBinding(s, doc).ok;
  if (!bound && s.model) {
    const mid = s.model.info.model_id;
    void ensureDocModel(doc).then(() => {
      const now = get();
      if (now.activeFindingId === id && activeDoc(now) === doc && now.model?.info.model_id !== mid && docBinding(now, doc).ok)
        selectFinding(id, opts);
    });
  }
  const value = motion ? initialMotionValue(motion, f) : 0;
  const view = eventInView(f, motion, value, homeEvent(f, motion)?.kind); // two places can lie at one position: the one that decides
  set({
    activeFindingId: f.id,
    scene,
    activeMotionId: motion?.id ?? null,
    motionValue: value,
    motionEvent: view?.exact ? view.kind : null,
    ...eventOverlays(s, f, motion, view),
    measurement: null,
    poseMeasure: null,
    compareRowId: null,
    isolated: null,
    selection: EMPTY_SEL,
    inspector: { kind: "none" },
    probeAgainst: { mode: "counterpart" },
  });
  if (motion) setDockTab("motion");
  if (opts.frame !== false) {
    const pair = measurePair(f, motion, keys ?? new Set(), value, view?.exact ? view.kind : null);
    const involved = pair ?? findingSolids(f, motion).filter((k) => !keys || keys.has(k));
    withViewer((v) => v.fit(involved.length ? involved : undefined), viewerError);
  }
}

/** Esc: close menus, leave modes, clear the selection, then return to the free view (all shown, CAD pose). */
export function escape(): void {
  if (get().pickRequest) {
    setPickRequest(null);
    return;
  }
  const s = get();
  if (s.contextMenu) return set({ contextMenu: null });
  if (s.measureMode) return set({ measureMode: false, measurePicks: [] });
  if (s.section.enabled) return set({ section: { ...s.section, enabled: false } });
  if (s.selectMode === "face") return set({ selectMode: "part" });
  if (s.selection.solids.length || s.selection.faces.length) return set({ selection: EMPTY_SEL });
  if (s.preview?.fromCheck) return set({ preview: null });     // phase 13 (A5): a check shown from the list
  if (s.activeFindingId || s.scene || s.highlights.length || s.markers.length || s.isolated || s.measurement) {
    clearFindingState();
    set({ isolated: null, measurement: null, hidden: {}, inspector: { kind: "none" } });
  }
}

// ------------------------------------------------------------------------------------------------ visibility

const stepOf = (s: WorkbenchState, what: string): ViewStep => ({ what, hidden: s.hidden, isolated: s.isolated, opacity: s.opacity });
/** Change what is drawn, and keep how it was for Undo. */
function changeView(what: string, patch: Partial<Pick<WorkbenchState, "hidden" | "isolated" | "opacity">>): void {
  set((s) => ({ ...patch, viewUndo: [...s.viewUndo.slice(-49), stepOf(s, what)], viewRedo: [] }));
}
export function undoView(): void {
  const u = get().viewUndo.at(-1);
  if (!u) return;
  set((s) => ({ hidden: u.hidden, isolated: u.isolated, opacity: u.opacity, viewUndo: s.viewUndo.slice(0, -1), viewRedo: [...s.viewRedo, stepOf(s, u.what)] }));
}
export function redoView(): void {
  const r = get().viewRedo.at(-1);
  if (!r) return;
  set((s) => ({ hidden: r.hidden, isolated: r.isolated, opacity: r.opacity, viewRedo: s.viewRedo.slice(0, -1), viewUndo: [...s.viewUndo, stepOf(s, r.what)] }));
}

export function setHidden(keys: string[], hide: boolean): void {
  if (!keys.length) return;
  const hidden = { ...get().hidden };
  for (const k of keys) {
    if (hide) hidden[k] = true;
    else delete hidden[k];
  }
  changeView(hide ? "hide" : "show", { hidden });
}

export function toggleHidden(keys: string[]): void {
  const h = get().hidden;
  const allHidden = keys.length > 0 && keys.every((k) => h[k]);
  setHidden(keys, !allHidden);
}

export function showAll(): void {
  const s = get();
  if (!Object.keys(s.hidden).length && !s.isolated && !Object.keys(s.opacity).length) return;
  changeView("show all", { hidden: {}, isolated: null, opacity: {} });
}

export function isolate(keys: string[] | null): void {
  const cur = get().isolated;
  if (!keys || !keys.length) {
    if (cur) changeView("isolate", { isolated: null });
    return;
  }
  const same = cur && cur.length === keys.length && cur.every((k) => keys.includes(k));
  changeView("isolate", { isolated: same ? null : [...keys] });
}

export function toggleTransparency(keys?: string[]): void {
  const s = get();
  const target = keys && keys.length ? keys : selectedSolids(s).length ? selectedSolids(s) : solidKeys(s).keys;
  if (!target.length) return;
  const allClear = target.every((k) => (s.opacity[k] ?? 1) < 1);
  const opacity = { ...s.opacity };
  for (const k of target) {
    if (allClear) delete opacity[k];
    else opacity[k] = 0.3;
  }
  changeView("see-through", { opacity });
}

/** The view as it was when the model was opened: every part, no cut, no tool, the standard direction. The finding stays selected. */
export function resetView(): void {
  showAll();
  set((s) => ({ section: { ...s.section, enabled: false }, measureMode: false, measurePicks: [], selectMode: "part", measurement: s.poseMeasure?.measurement ?? null }));
  withViewer((v) => {
    v.viewStandard("iso");
  }, viewerError);
}

// ------------------------------------------------------------------------------------------------ selection + picks

export function setSelection(sel: Selection, inspect = true): void {
  let inspector: InspectorTarget = get().inspector;
  if (inspect) {
    if (sel.faces.length === 1 && !sel.solids.length) inspector = { kind: "face", ...sel.faces[0] };
    else if (sel.solids.length >= 1) inspector = { kind: "solid", key: sel.solids[sel.solids.length - 1] };
    else if (!sel.faces.length && inspector.kind !== "measurement") inspector = { kind: "none" };
  }
  set({ selection: sel, inspector });
  if (inspector.kind === "face") void loadFaceInfo(inspector.solid, inspector.face_index);
}

export function selectSolids(keys: string[], additive = false): void {
  const cur = get().selection;
  if (!additive) return setSelection({ solids: [...keys], faces: [] });
  const solids = new Set(cur.solids);
  const allIn = keys.every((k) => solids.has(k));
  for (const k of keys) {
    if (allIn) solids.delete(k);
    else solids.add(k);
  }
  setSelection({ solids: [...solids], faces: cur.faces });
}

export function selectFace(solid: string, face_index: number, additive = false): void {
  const cur = get().selection;
  if (!additive) return setSelection({ solids: [], faces: [{ solid, face_index }] });
  const exists = cur.faces.some((f) => f.solid === solid && f.face_index === face_index);
  const faces = exists
    ? cur.faces.filter((f) => !(f.solid === solid && f.face_index === face_index))
    : [...cur.faces, { solid, face_index }];
  setSelection({ solids: cur.solids, faces });
}

export async function loadFaceInfo(solid: string, face_index: number): Promise<void> {
  const s = get();
  const model = s.model;
  if (!model) return;
  const k = faceKey(solid, face_index);
  const cur = s.faceInfo[k];
  if (cur && cur !== "loading" && !("error" in cur)) return;
  set((st) => ({ faceInfo: { ...st.faceInfo, [k]: "loading" } }));
  try {
    const info = await api.face(model.info.model_id, solid, face_index);
    if (get().model !== model) return;
    set((st) => ({ faceInfo: { ...st.faceInfo, [k]: info } }));
  } catch (e) {
    if (get().model !== model) return; // P7: an error of another model is not this face's
    set((st) => ({ faceInfo: { ...st.faceInfo, [k]: { error: errText(e).message } } }));
  }
}

export function handlePick(e: PickEvent): void {
  const s = get();
  if (s.pickRequest && e.button === 0) {
    if (e.solid) s.pickRequest.onPick(e);
    return;
  }
  if (e.button === 2) {
    if (e.solid && !selectedSolids(s).includes(e.solid) && !s.measureMode) selectSolids([e.solid]);
    set({ contextMenu: { x: e.client[0], y: e.client[1], solid: e.solid, face_index: e.face_index } });
    return;
  }
  if (e.button !== 0) return;
  if (s.contextMenu) set({ contextMenu: null });
  if (s.measureMode) {
    if (!e.solid) return;
    const ref: EntityRef = (e.alt || s.selectMode === "face") && e.face_index ? { solid: e.solid, face_index: e.face_index } : { solid: e.solid };
    addMeasurePick(ref);
    return;
  }
  const additive = e.ctrl || e.meta;
  if (!e.solid) {
    if (!additive && !e.shift) setSelection(EMPTY_SEL);
    return;
  }
  if ((e.alt || s.selectMode === "face") && e.face_index) selectFace(e.solid, e.face_index, additive);
  else selectSolids([e.solid], additive);
  if (get().rightTab !== "editor") setRightTab("inspector");   // an open editor keeps the panel (phase 12)
}

/**
 * phase 13 (A2): a click on a solid in the Assembly tree while a part pick is active assigns it exactly like a click in
 * the view. Returns true when the click was consumed by the pick.
 */
export function treePick(solids: string[], ev: { shiftKey?: boolean; ctrlKey?: boolean; altKey?: boolean; metaKey?: boolean }): boolean {
  const req = get().pickRequest;
  if (get().measureMode && solids.length === 1) { // the tree counts for the measuring tool, too: a part inside is easier to hit there
    addMeasurePick({ solid: solids[0] });
    return true;
  }
  if (!req) return false;
  if (req.wantFace) {
    toast("warn", "This pick needs a face: click the face in the 3D view (the tree lists whole parts).");
    return true;
  }
  if (solids.length !== 1) {
    toast("warn", solids.length ? `This node holds ${solids.length} solids: expand it and pick one part.` : "This node holds no solid.");
    return true;
  }
  req.onPick({
    solid: solids[0],
    face_index: null,
    point_mm: null,
    button: 0,
    shift: !!ev.shiftKey,
    ctrl: !!ev.ctrlKey,
    alt: !!ev.altKey,
    meta: !!ev.metaKey,
    client: [0, 0],
  });
  return true;
}

export function handleHover(e: PickEvent): void {
  const s = get();
  if (s.hoverSolid === e.solid && s.cursor === e.point_mm) return;
  set({ hoverSolid: e.solid, cursor: e.point_mm });
}

// ------------------------------------------------------------------------------------------------ viewer commands

export function fitAll(): void {
  withViewer((v) => v.fit(), viewerError);
}

export function fitSelection(): void {
  const sel = selectedSolids(get());
  withViewer((v) => v.fit(sel.length ? sel : undefined), viewerError);
}

export function fitKeys(keys: string[]): void {
  withViewer((v) => v.fit(keys.length ? keys : undefined), viewerError);
}

export function viewStandard(view: StandardView): void {
  withViewer((v) => v.viewStandard(view), viewerError);
}

/** `gap_mm`: the gap that is to be seen in the cut; the view then goes so close that it is at least 20 px wide in a view 800 px high. */
export function viewStandardAt(view: StandardView, xyz: Vec3, gap_mm?: number | null): void {
  const m = get().model;
  let r = 20;
  if (m) {
    const b = m.info.bbox_mm;
    r = Math.max(4, Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) * 0.2);
  }
  const close = typeof gap_mm === "number" && gap_mm > 1e-3 ? Math.max(1, gap_mm * 20) : Infinity;
  withViewer((v) => v.viewStandardAt(view, xyz, Math.min(r, close)), viewerError);
}

export function focusPoint(xyz: Vec3): void {
  const m = get().model;
  let r = 20;
  if (m) {
    const b = m.info.bbox_mm;
    r = Math.max(4, Math.hypot(b[3] - b[0], b[4] - b[1], b[5] - b[2]) * 0.2);
  }
  withViewer((v) => v.focusPoint(xyz, r), viewerError);
}

export function toggleProjection(): void {
  set((s) => ({ projection: s.projection === "perspective" ? "orthographic" : "perspective" }));
}

export function setSection(patch: Partial<SectionUi>): void {
  set((s) => {
    const next = { ...s.section, ...patch };
    if (patch.axis !== undefined && patch.axis !== s.section.axis && s.model && patch.offset_mm === undefined) {
      const b = s.model.info.bbox_mm;
      next.offset_mm = (b[next.axis] + b[next.axis + 3]) / 2;
    }
    return { section: next };
  });
}

export function toggleMeasureMode(on?: boolean): void {
  const next = on ?? !get().measureMode;
  set({ measureMode: next, measurePicks: [], contextMenu: null });
}

export function measureFrom(ref: EntityRef): void {
  set({
    measureMode: true,
    measurePicks: [ref],
    contextMenu: null,
    selection: {
      solids: ref.face_index ? [] : [ref.solid],
      faces: ref.face_index ? [{ solid: ref.solid, face_index: ref.face_index }] : [],
    },
  });
}

export function addMeasurePick(ref: EntityRef): void {
  const had = get().measurePicks[0];
  if (had && had.solid === ref.solid && (!had.face_index || !ref.face_index || had.face_index === ref.face_index)) {
    toast("info", "That is the same part again. Click the other one, in the view or in the list of parts");
    return;
  }
  const picks = [...get().measurePicks, ref];
  const sel: Selection = {
    solids: picks.filter((p) => !p.face_index).map((p) => p.solid),
    faces: picks.filter((p) => p.face_index).map((p) => ({ solid: p.solid, face_index: p.face_index! })),
  };
  if (picks.length < 2) {
    set({ measurePicks: picks, selection: sel });
    return;
  }
  set({ measurePicks: [], selection: sel });
  void runMeasure(picks[0], picks[1]);
}

let measureSeq = 0;

/** Phase 17 (P7): what a measurement was asked for. Its reply is shown only while all of this is still on screen. */
function measureAsk(s: WorkbenchState) {
  const { model, scene, activeFindingId, motionEvent } = s;
  const ask: Ask = { modelId: model?.info.model_id, doc: s.activeDocPath, motion: s.activeMotionId, value: s.motionValue };
  return { seq: ++measureSeq, doc: activeDoc(s), model, scene, activeFindingId, motionEvent, ask };
}
function stillAsked(a: ReturnType<typeof measureAsk>): boolean {
  const s = get();
  return (
    a.seq === measureSeq &&
    a.doc === activeDoc(s) &&
    a.model === s.model &&
    a.scene === s.scene &&
    a.activeFindingId === s.activeFindingId &&
    a.motionEvent === s.motionEvent &&
    sameAsk(a.ask, { modelId: s.model?.info.model_id, doc: s.activeDocPath, motion: s.activeMotionId, value: s.motionValue })
  );
}

let picksRunning = 0;
async function runMeasure(a: EntityRef, b: EntityRef): Promise<void> {
  const s = get();
  if (!s.model) return;
  const poses = posesNow(s);
  const ask = measureAsk(s);
  const late = () => {
    if (stillAsked(ask)) return false;
    log("info", "Measurement: reply discarded (the model, result or pose changed while measuring)");
    return true;
  };
  picksRunning++;
  set({ measuring: true });
  try {
    const m = await api.measure(s.model.info.model_id, a, b, Object.keys(poses).length ? poses : undefined);
    if (late()) return;
    set({ measurement: m, inspector: { kind: "measurement" } });
    setRightTab("inspector");
  } catch (e) {
    if (!late()) reportError("Measurement failed", e);
  } finally {
    if (!--picksRunning) set({ measuring: false });
  }
}

export function clearMeasurement(): void {
  set((s) => ({ measurement: null, inspector: s.inspector.kind === "measurement" ? { kind: "none" } : s.inspector }));
}

/** The result that a run with this file is compared with: the newest one of the project that checked other contents. A file is never compared with itself (second
 * cold user, 5: after the revision had been taken over, December stood beside December). */
export async function comparedWith(role: string, sha: string | null | undefined): Promise<string | null> {
  const project = get().project?.path;
  if (!project || !sha) return null;
  const list = await api.deliveries(project).then((r) => r.deliveries, () => []);
  return lastOfAnother(list, role, sha)?.result ?? null;
}

/** Check a file in place of the project's own, against the same requirements, and compare it with the result on screen; when that is of the very same file, with
 * the last one of another. */
export async function checkRevision(role: string, path: string, along: Record<string, string> = {}): Promise<void> {
  if (refused("project check")) return;
  const doc = activeDoc(get()), project = get().project;
  if (!project) return;
  const mine = !!doc && doc.findings.length > 0 && doc.replay == null && !!doc.project?.file && samePath(doc.project.file, project.path);
  const shown = mine ? (doc!.inputs.find((i) => i.role === role) ?? doc!.inputs[0]) : null;
  const baseline = !mine ? null : shown && samePath(shown.file, path) ? await comparedWith(role, shown.sha256) : doc!.source.path;
  if (get().project !== project) return;
  const inputs = { ...along, [role]: path };
  set((s) => ({ tried: { ...s.tried, ...inputs } }));
  setRunOptions({ inputs, baseline });
  try {
    await runProjectCheck();
  } finally {
    if (get().project?.path === project.path) setRunOptions({ inputs: {}, baseline: null }); // also when it never came to a run
  }
}

/** The project's page has nothing more to say of a file that was tried. */
export function forgetTried(role: string): void {
  set((s) => ({ tried: Object.fromEntries(Object.entries(s.tried).filter(([r]) => r !== role)) }));
}

/** Take a revised export of one input, check it against the same requirements, and compare. `along`: files of other inputs that are tried in the same run; the chooser names them. */
export function startRevision(role?: string, along: Record<string, string> = {}): void {
  if (refused("project check")) return;
  const s = get();
  const input = s.project?.inputs.find((i) => i.role === role) ?? s.project?.inputs[0];
  if (!input) return;
  const beside = Object.values(along).map(basename).join(" and ");
  openFileDialog({
    title: `Revised STEP file in place of ${basename(input.file)}${beside ? `, tried together with ${beside}` : ""}`,
    kinds: ["step"],
    multi: false,
    confirmLabel: "Check this revision",
    onPick: (paths) => {
      if (!paths[0]) return;
      void checkRevision(input.role, paths[0], along);
    },
  });
}

/** Close everything that is open. */
export function closeAll(): void {
  if (get().project) {
    closeProject();
    if (get().project) return; // an unsaved edit is kept
  }
  for (const d of get().docs) closeDoc(d.source.path);
  closeModel();
}

export function setSelectMode(selectMode: "part" | "face"): void {
  set({ selectMode, contextMenu: null });
}

export function setViewerStatus(status: WorkbenchState["viewerStatus"], error: string | null = null): void {
  set({ viewerStatus: status, viewerError: error });
}

export function setCamera(projection: "perspective" | "orthographic", mmPerPx: number): void {
  const s = get();
  if (s.projection === projection && s.mmPerPx === mmPerPx) return;
  set({ projection, mmPerPx });
}

export function closeContextMenu(): void {
  set({ contextMenu: null });
}

// ------------------------------------------------------------------------------------------------ motion

export function setMotionValue(v: number): void {
  movePose(v);
}

/**
 * Phase 17 (P6): the only way the pose of a motion changes. What belongs to the old pose goes with it: a dimension of a
 * solid that has moved, and the measured value of that pose. Highlights and markers follow the event now in view.
 */
function movePose(v: number, event: EventKind | null = null, extra: Partial<WorkbenchState> = {}): void {
  const s = get();
  const m = activeMotion(s);
  if (!m) return;
  const motionValue = clampValue(v, m.param);
  const motionEvent = event ?? (motionValue === s.motionValue ? s.motionEvent : null);
  const patch: Partial<WorkbenchState> = { ...extra, motionValue, motionEvent };
  const dim = s.measurement;
  if (motionValue !== s.motionValue || motionEvent !== s.motionEvent) {
    patch.poseMeasure = null;
    if (dim && (dim.posed || m.moving.includes(dim.a.solid) || m.moving.includes(dim.b.solid))) {
      patch.measurement = null;
      if (s.inspector.kind === "measurement") patch.inspector = { kind: "none" };
    }
  }
  const f = activeFinding(s);
  const view = eventInView(f, m, motionValue, motionEvent);
  if (f && eventKey(view) !== eventKey(viewedEvent(s))) Object.assign(patch, eventOverlays(s, f, m, view));
  set(patch);
}

function tick(t: number): void {
  const s = get();
  const m = activeMotion(s);
  if (!s.playing || !m) {
    rafId = 0;
    return;
  }
  const dt = rafLast ? (t - rafLast) / 1000 : 0;
  rafLast = t;
  const r = advance(s.motionValue, dt, s.speed, m.param, s.loop);
  movePose(r.value, null, { playing: !r.ended });
  rafId = r.ended ? 0 : requestAnimationFrame(tick);
}

export function play(): void {
  const s = get();
  const m = activeMotion(s);
  if (!m || s.playing) return;
  movePose(playStart(s.motionValue, m.param), null, { playing: true });
  rafLast = 0;
  if (!rafId) rafId = requestAnimationFrame(tick);
}

export function stopPlayback(): void {
  if (rafId) cancelAnimationFrame(rafId);
  rafId = 0;
  if (get().playing) set({ playing: false });
}

export function togglePlay(): void {
  if (get().playing) stopPlayback();
  else play();
}

export function stepMotion(dir: 1 | -1, mult = 1): void {
  const s = get();
  const m = activeMotion(s);
  if (!m) return;
  stopPlayback();
  movePose(stepValue(s.motionValue, dir, m.param, mult, s.loop));
}

export function motionToStart(): void {
  const m = activeMotion(get());
  if (!m) return;
  stopPlayback();
  movePose(m.param.min);
}

export function motionToEnd(): void {
  const m = activeMotion(get());
  if (!m) return;
  stopPlayback();
  movePose(m.param.max);
}

export function jumpFirstFailure(): boolean {
  const m = activeMotion(get());
  if (!m?.first_failure || !Number.isFinite(m.first_failure.value)) return false;
  stopPlayback();
  movePose(m.first_failure.value, "first");
  return true;
}

export function jumpWorst(): boolean {
  const m = activeMotion(get());
  if (!m?.worst || !Number.isFinite(m.worst.value)) return false;
  stopPlayback();
  movePose(m.worst.value, worstEvent(m));
  return true;
}

export function jumpMarker(dir: 1 | -1): void {
  const s = get();
  const m = activeMotion(s);
  if (!m) return;
  const mk = adjacentMark(timelineMarks(m), s.motionValue, dir);
  if (!mk) return;
  stopPlayback();
  movePose(mk.value, mk.kind === "first_failure" ? "first" : mk.kind === "limiting" ? "limiting" : mk.kind === "worst" ? worstEvent(m) : null);
}

/** Go to a recorded event (the witness list's Locate): its pose, with that event in view. */
export function showEvent(kind: EventKind, value: number): void {
  stopPlayback();
  movePose(value, kind);
}

export function setSpeed(speed: number): void {
  set({ speed });
}

export function setLoop(loop: boolean): void {
  set({ loop });
}

/** Sampled distances along the active motion (SPEC 3.3): exact at each pose, never a proof, never a verdict. */
export async function runProbe(count = 121): Promise<void> {
  const asked = activeMotion(get());
  const blocked = await bindGeometry(); // rc2: never probe another revision's geometry
  if (activeMotion(get()) !== asked) return; // P7: another motion was selected while the geometry was checked
  if (blocked) {
    toast("warn", `Probe not run: ${blocked}`);
    return;
  }
  const s = get();
  const m = activeMotion(s);
  const doc = activeDoc(s);
  if (!m || !s.model || !doc) return;
  const key = probeKey(doc, m.id);
  if (s.probes[key]?.status === "running") return;
  const keys = solidKeys(s).set;
  const moving = m.moving.filter((k) => keys.has(k));
  const { against, mode: againstMode } = probeTargets(s);
  if (!moving.length || !against.length) {
    toast("warn", "Nothing to probe: the moving solids or the other present solids are not in the loaded model");
    return;
  }
  const present = Array.isArray(m.state?.present) ? m.state.present.filter((k) => keys.has(k)) : undefined;
  const statePoses = currentPoses(null, null, m.state ?? null);
  for (const k of m.moving) delete statePoses[k];
  const values = linspace(m.param.min, m.param.max, count);
  const parts = chunk(values, 12);
  const modelId = s.model.info.model_id;
  const update = (p: Partial<ProbeState>) =>
    set((st) => ({ probes: { ...st.probes, [key]: { ...(st.probes[key] as ProbeState), ...p } } }));
  set((st) => ({
    probes: {
      ...st.probes,
      [key]: { status: "running", done: 0, total: values.length, samples: [], moving, against, againstMode },
    },
  }));
  const samples: ProbeSample[] = [];
  let doneValues = 0;
  try {
    for (const vals of parts) {
      const r = await api.probe({
        model_id: modelId,
        motion: m,
        moving,
        against,
        values: vals,
        present,
        poses: Object.keys(statePoses).length ? statePoses : undefined,
      });
      if (get().model?.info.model_id !== modelId || activeDoc(get()) !== doc)
        throw new Error("the model or the result changed while probing: samples discarded");
      samples.push(...r.samples);
      doneValues += vals.length;
      update({
        done: doneValues,
        samples: [...samples],
        note: r.note,
        truncated: r.truncated,
      });
    }
    samples.sort((a, b) => a.value - b.value);
    update({ status: "done", done: values.length, samples });
    log("info", `Probed ${samples.length} sampled poses along ${m.id} (sampled: not a proof)`);
  } catch (e) {
    update({ status: "error", error: errText(e).message, done: 0, samples: [] });
    reportError("Probe failed", e);
  }
}

/** Present solids other than the moving ones, in the motion's state. */
export function probeCandidates(s: WorkbenchState): string[] {
  const m = activeMotion(s);
  if (!m || !s.model) return [];
  const sh = sceneHiddenSet(s);
  return solidKeys(s).keys.filter((k) => !sh.has(k) && !m.moving.includes(k));
}

/**
 * What the probe measures against. Default: the counterpart of the pair in view (P6: the event on screen, not always the
 * first failure), so a declared bearing contact elsewhere does not pin every sample at 0.
 */
export function probeTargets(s: WorkbenchState): { against: string[]; mode: ProbeState["againstMode"] } {
  const candidates = probeCandidates(s);
  const pa = s.probeAgainst;
  if (pa.mode === "all") return { against: candidates, mode: "all" };
  if (pa.mode === "pick") return { against: pa.keys.filter((k) => candidates.includes(k)), mode: "pick" };
  const cp = viewedCounterpart(s, candidates);
  return cp.length ? { against: cp, mode: "counterpart" } : { against: candidates, mode: "counterpart-fallback" };
}

/** The other solid of the pair in view, when the loaded model holds it. */
export function viewedCounterpart(s: WorkbenchState, candidates = probeCandidates(s)): string[] {
  return pairCounterpart(activeFinding(s), activeMotion(s), new Set(candidates), s.motionValue, s.motionEvent);
}

export function setProbeAgainst(pa: ProbeAgainst): void {
  set({ probeAgainst: pa });
}

export function clearProbe(): void {
  const s = get();
  const m = activeMotion(s);
  if (!m) return;
  const key = probeKey(activeDoc(s), m.id);
  const probes = { ...s.probes };
  delete probes[key];
  set({ probes });
}

/** Exact distance of the pair in view at the current (visual) pose: one exact sample, not a proof. */
export async function measureAtPose(): Promise<void> {
  stopPlayback(); // the pose that is measured is the pose the button was pressed at
  const start = get();
  const moved = () => {
    const now = get();
    return activeMotion(now) !== activeMotion(start) || now.motionValue !== start.motionValue || now.motionEvent !== start.motionEvent;
  };
  const blocked = await bindGeometry(); // rc2 (review W2): only on the selected result's own geometry
  if (moved()) return; // P7: asked for another motion, pose or event
  if (blocked) {
    const st = get();
    const mm = activeMotion(st);
    set({ poseMeasure: { status: "error", value: st.motionValue, motionId: mm?.id ?? "", pair: ["", ""], error: blocked } });
    toast("warn", `Measure at pose not run: ${blocked}`);
    return;
  }
  const s = get();
  const m = activeMotion(s);
  const f = activeFinding(s);
  if (!m || !s.model) return;
  const pair = measurePair(f, m, solidKeys(s).set, s.motionValue, s.motionEvent);
  if (!pair) {
    toast("warn", "No solid pair to measure for this motion in the loaded model");
    return;
  }
  const value = s.motionValue;
  const poses = posesNow(s);
  const ask = measureAsk(s);
  set({ poseMeasure: { status: "running", value, motionId: m.id, pair } });
  // rc2, Phase 17: a reply, or an error, for another model, result, motion, event or pose is discarded, never shown for the
  // current one. A changed pose has already cleared the running state; a newer measurement owns it.
  const late = () => {
    if (stillAsked(ask)) return false;
    if (ask.seq === measureSeq && get().poseMeasure?.status === "running") set({ poseMeasure: null });
    log("info", "Measure at pose: reply discarded (the model, result or pose changed while measuring)");
    return true;
  };
  try {
    const meas = await api.measure(s.model.info.model_id, { solid: pair[0] }, { solid: pair[1] }, poses);
    if (late()) return;
    set({ poseMeasure: { status: "done", value, motionId: m.id, pair, measurement: meas }, measurement: meas });
  } catch (e) {
    if (late()) return;
    set({ poseMeasure: { status: "error", value, motionId: m.id, pair, error: errText(e).message } });
    reportError("Measure at pose failed", e);
  }
}

/** The gap of the pair in view, measured at the pose in view without being asked for: the dimension on the model and the numbers beside it
 * (ui/lib/shownGap.ts asks for it when a position has come to rest). As every measurement it is one distance of the STEP bodies at one position, exact
 * only when the server says so, shown only while that position, result and model are on screen, and no verdict. It stands back: what the user has
 * measured, or is measuring, stays. A failure is quiet (the finding stands without it) and answers false. */
export async function measureShownGap(look = false): Promise<boolean> {
  const s = get();
  const m = activeMotion(s);
  const f = activeFinding(s);
  if (!s.model || !f || s.preview || s.playing || s.measuring || s.measurement || s.poseMeasure || !docBinding(s).ok) return false;
  const value = m ? s.motionValue : undefined;
  const pair = measurePair(f, m, solidKeys(s).set, value, s.motionEvent);
  if (!pair) return false;
  const ask = measureAsk(s);
  set({ poseMeasure: { status: "running", value: s.motionValue, motionId: m?.id ?? "", pair } });
  let measurement: Measurement | null = null;
  try {
    measurement = await api.measure(s.model.info.model_id, { solid: pair[0] }, { solid: pair[1] }, posesNow(s));
  } catch (e) {
    log("info", `The gap of ${pair.join(" / ")} was not measured: ${errText(e).message}`);
  }
  if (!stillAsked(ask)) {
    if (ask.seq === measureSeq && get().poseMeasure?.status === "running") set({ poseMeasure: null });
    return false;
  }
  if (!measurement) {
    set({ poseMeasure: null });
    return false;
  }
  set({ poseMeasure: { status: "done", value: s.motionValue, motionId: m?.id ?? "", pair, measurement }, measurement });
  if (look) {
    const { point_a_mm: a, point_b_mm: b } = measurement;
    withViewer((v) => v.lookAtGap?.(a, b, pair, m?.translation?.direction ?? null), viewerError);
  }
  return true;
}

// ------------------------------------------------------------------------------------------------ comparison

let revisionSeq = 0;
/** The finding of another result that is about the same check: "Before" and "After" show the same thing of both. */
const sameCheck = (doc: EvidenceDoc, f: EvidenceDoc["findings"][number] | null) =>
  (f && (doc.findings.find((x) => x.requirement_id === f.requirement_id && x.procedure === f.procedure && x.operation === f.operation && x.aspect === f.aspect) ?? doc.findings.find((x) => x.requirement_id === f.requirement_id))) ?? firstToOpen(doc.findings) ?? doc.findings[0];

/** Which side of the comparison is on screen. "Before": the earlier file with its own result. "After" and "Both": the later file with its own; in "Both" the
 * earlier shape of the changed parts lies over it. The model and the result change in one step, never one without the other. */
export async function setRevisionView(view: RevisionView): Promise<void> {
  const doc = comparisonDoc(get());
  const cmp = doc?.comparison;
  if (!doc || !cmp) return;
  const path = doc.source.path;
  const before = comparisonFiles(cmp, "before");
  const after = comparisonFiles(cmp, "after");
  // Phase 17 (P7): only while this comparison is selected and no other view of it was asked for since
  const seq = ++revisionSeq;
  const wanted = () => comparisonDoc(get())?.source.path === path && seq === revisionSeq;
  const dropped = () => {
    if (wanted()) return false;
    if (seq === revisionSeq) set({ revisionLoading: false });
    return true;
  };
  set({ revisionLoading: true });
  try {
    const f = activeFinding(get()), tab = get().rightTab, dock = get().dockTab;
    let shown: EvidenceDoc | null = doc;
    let overlay: SolidMesh[] | null = null;
    if (view === "before") {
      if (!before.length) throw new Error("the comparison names no before inputs");
      const file = cmp.before?.file, at = !file ? null : file.startsWith("/") ? file : path.replace(/[^/]*$/, "") + file;
      shown = at ? (get().docs.find((d) => d.source.path === at) ?? (await loadSnapshot(at, get().project?.path ?? null).catch(() => null))) : null;
      if (dropped()) return;
      // no result of the earlier file: its model is shown without any verdict, never with the later one's
      if (shown && !sameFiles(docModelFiles(shown), before)) shown = null;
      if (!sameFiles(before, get().model?.files))
        await loadModelFiles(before, "before: " + before.map(basename).join(", "), false, wanted);
      if (dropped()) return;
    } else {
      if (!after.length) throw new Error("the comparison names no after inputs");
      if (!sameFiles(after, get().model?.files))
        await loadModelFiles(after, "after: " + after.map(basename).join(", "), false, wanted);
      if (dropped()) return;
      if (view === "overlay") {
        if (!before.length) throw new Error("the comparison names no before inputs");
        const bm = await fetchModel(before);
        if (dropped()) return;
        const changed = new Set(changedSolids(cmp, "before", bm.info));
        overlay = bm.meshes.filter((x) => changed.has(x.key));
        if (!overlay.length) toast("info", "There is no changed part to lay over the new revision. The comparison knows only the parts that a check names");
      }
    }
    const key = shown?.source.path ?? null, had = get().activeDocPath;
    set((s) => ({
      ...(shown && !s.docs.some((d) => d.source.path === key) ? { docs: [...s.docs, shown], stale: { ...s.stale, [key!]: asStale(initialStatus(shown, s.project?.path ?? null)) } } : {}),
      activeDocPath: key, comparedIn: view === "before" ? path : null, revisionView: view, overlay, revisionLoading: false,
    }));
    if (key !== had) {
      clearFindingState();
      if (key && !get().stale[key]?.assessment) void checkStale(key);
      const same = shown?.findings.length ? sameCheck(shown, f) : undefined;
      if (same) selectFinding(same.id, { frame: false }); // the same check, seen from the same side
      if (!shown) toast("warn", "The earlier result cannot be read, so the earlier file is shown without a verdict");
    }
    set({ rightTab: tab, dockTab: dock });
    applyCompareHighlights();
  } catch (e) {
    if (dropped()) return;
    set({ revisionLoading: false });
    reportError(`Could not show the ${view} revision`, e);
  }
}

function applyCompareHighlights(): void {
  const s = get();
  if (activeFinding(s)) return; // the finding on screen has its own marks, of its own result
  const cmp = comparisonDoc(s)?.comparison;
  if (!cmp) return;
  const side = s.revisionView === "before" ? "before" : "after";
  const keys = solidKeys(s).set;
  const hl: Highlight[] = changedSolids(cmp, side, s.model?.info)
    .filter((k) => keys.has(k))
    .map((k) => ({ solid: k, role: "changed" as const }));
  const row = cmp.rows.find((r) => r.id === s.compareRowId);
  if (row) for (const k of row.parts ?? []) if (keys.has(k)) hl.push({ solid: k, role: "limiting" });
  set({ highlights: hl });
}

export function selectCompareRow(id: string): void {
  const s = get();
  const cmp = comparisonDoc(s)?.comparison;
  const row = cmp?.rows.find((r) => r.id === id);
  if (!cmp || !row) return;
  stopPlayback();
  // the row's place is of one side only: it is marked on that side's model, never on the other one
  const place = row.where?.xyz_mm && (row.where.side ?? "after") === (s.revisionView === "before" ? "before" : "after") ? row.where : null;
  set({
    compareRowId: id,
    activeFindingId: null,
    activeMotionId: null,
    scene: null,
    markers: place ? [{ id: "cmp:" + id, xyz_mm: place.xyz_mm!, kind: "where", label: compareLocation(id, place) }] : [],
  });
  applyCompareHighlights();
  // frame the row's solids (context stays visible); without solids, centre on where with a wide radius
  const keys = solidKeys(get()).set;
  const parts = (row.parts ?? []).filter((k) => keys.has(k));
  if (parts.length) fitKeys(parts);
  else if (place) focusPoint(place.xyz_mm!);
}

// ------------------------------------------------------------------------------------------------ project + jobs

/**
 * Open a project summary. `fromResult`: opened because a result names it; no tab switch, no model load (the result's
 * own inputs are the model), and a missing project file is logged rather than raised.
 */
/** Phase 12: called with the path whenever a project opens (the authoring module keeps its document in step). */
export const projectOpenHooks: ((path: string) => void)[] = [];

export async function openProject(path: string, opts: { fromResult?: boolean; again?: boolean } = {}): Promise<void> {
  if (get().project && get().project?.path !== path && !mayLeave("Open another project")) return;
  const seq = ++projectSeq;
  set({ projectLoading: true });
  try {
    const project = await api.project(path);
    if (seq !== projectSeq) return; // P7: another project was opened (or this one closed) meanwhile
    const same = get().project?.path === path;
    if (!same && !opts.fromResult) clearDocument(path, project.inputs.map((i) => i.file));
    set({ project, stale: {}, projectLoading: false, ...(same ? {} : { tried: {}, runOptions: { inputs: {}, baseline: null, no_tolerance: false } }) });
    refreshStaleNow();
    for (const h of projectOpenHooks) h(path);
    if (opts.again && same) return void log("info", `Read ${basename(path)} again: it was changed outside of this window`, path);
    if (opts.fromResult) {
      log("info", `Opened project ${project.name || basename(path)} (named by the open result)`, path);
      return;
    }
    addRecent(path, "project", project.name || undefined);
    setLeftTab("project");
    const files = project.inputs.map((i) => i.file);
    if (
      files.length &&
      project.inputs.every((i) => i.exists) &&
      !sameFiles(files, get().model?.files) &&
      !get().modelLoading
    )
      await loadModelFiles(files);
  } catch (e) {
    if (seq !== projectSeq) return;
    set({ projectLoading: false });
    if (opts.fromResult) log("warn", `The result names project ${path}, which could not be read: ${errText(e).message}`);
    else reportError(`Could not read project ${basename(path)}`, e);
  }
}

/** False: there is unsaved work, and the user stays. */
export function closeProject(): boolean {
  if (!mayLeave("Close the project")) return false;
  ++projectSeq;
  set({ project: null, projectLoading: false, stale: {}, laterTrial: null, tried: {}, runOptions: { inputs: {}, baseline: null, no_tolerance: false } });
  refreshStaleNow();
  return true;
}

export function setRunOptions(patch: Partial<RunOptions>): void {
  set((s) => ({ runOptions: { ...s.runOptions, ...patch } }));
}

/**
 * Override one input for the next run. The first override pre-fills the baseline with the open result of this project
 * (re-check a revised input against it). The comparison shows what changed, as recorded; no fix is credited.
 */
export function setRunInput(role: string, path: string | null): void {
  const s = get();
  const inputs = { ...s.runOptions.inputs };
  if (path) inputs[role] = path;
  else delete inputs[role];
  const patch: Partial<RunOptions> = { inputs };
  const doc = activeDoc(s);
  if (path && !s.runOptions.baseline && doc && !doc.comparison && doc.replay == null && s.project && doc.project?.file === s.project.path) {
    patch.baseline = doc.source.path;
    log("info", `Baseline set to the open result ${basename(doc.source.path)}`);
  }
  setRunOptions(patch);
}

export function setPickRequest(r: PickRequest | null): void {
  const prev = get().pickRequest;
  if (prev && prev !== r) prev.onCancel?.();
  set({ pickRequest: r });
}

export function setPreview(p: PreviewState | null): void {
  set({ preview: p });
}

/** Start a job (phase 12 callers: the editor's Run, DFMA). autoOpen: open its result when it finishes. */
export function startJob(req: JobRequest, autoOpen = true): Promise<Job | null> {
  return submitJob(req, autoOpen, true);
}

export async function cancelJob(id: string): Promise<void> {
  try {
    const j = await api.cancelJob(id);
    set((s) => ({ jobs: s.jobs.map((x) => (x.id === j.id ? j : x)) }));
    log("warn", `Cancelled ${jobLabel(j)}, job ${id}: no verdict`);
    schedulePoll(300);
  } catch (e) {
    // Phase 16 rc2 (W4): a cancel that arrives after the run finished is refused, finally and distinctly; the job then
    // ends with its own result (nothing was cancelled)
    if (e instanceof ApiError && (e.code === "cancel_too_late" || e.code === "not_cancellable")) {
      toast("info", `Not cancelled: ${e.message}`);
      schedulePoll(200);
      return;
    }
    reportError("Could not cancel the job", e);
  }
}

export interface StaleInfo {
  assessment?: import("../workflow/logic").Assessment;
  stale: boolean | null;
  reasons: string[];
  /** rc2: when this assessment was last confirmed by the server (ms since epoch) */
  checkedAt?: number;
  /** the same moment on the page's own clock, which cannot be set (workflow/product.ts, freshness) */
  checkedSteady?: number;
  /** Phase 16 (W2): when the server last confirmed this result as current (kept through failed refreshes) */
  verifiedAt?: number;
  /** phase 13 (lane Q D1): "imported" (not written by a run of this Workbench) or "altered" (edited after the run) */
  provenance?: {
    status: "run" | "imported" | "altered";
    why: string | null;
    /** P13-E6: a run whose embedded revision comparison rests on a baseline this Workbench did not run */
    baseline?: { status: "imported" | "altered"; why: string } | null;
  } | null;
}

/** phase 13 (lane Q D1): a result is the project's current verification only when it is not stale AND this
 * Workbench's own run wrote exactly these bytes. Anything else is shown as recorded, labelled. */
export function notCurrent(st: StaleInfo | undefined): string | null {
  return historical(st);
}

export function comparisonNotCurrent(st: StaleInfo | undefined) {
  return { label: historical(st) ?? "CURRENT", why: "The program does not confirm repairs: it compares two results, as recorded." };
}

export async function checkStale(path: string): Promise<void> {
  const doc = get().docs.find(d => d.source.path === path);
  const project = get().project?.path ?? null;
  if (!doc) return;
  await refreshClaim(doc, project, info => {
    if ((get().project?.path ?? null) === project && get().docs.some((d) => sameDoc(d, doc)))
      set(s => ({stale: {...s.stale, [path]: info}}));
  });
}

let staleTimer: ReturnType<typeof setTimeout> | null = null;
/** Re-check every open result (debounced): after a save, an adopted revision or the window regaining focus. */
export function refreshStale(): void {
  if (staleTimer) clearTimeout(staleTimer);
  invalidateRequests();
  set({stale: {}});
  staleTimer = setTimeout(refreshStaleNow, 150);
}

function refreshStaleNow(): void {
  for (const d of get().docs) void checkStale(d.source.path);
}

/** Handlers for result kinds the evidence adapter does not read (registered by the DFMA module). */
export const resultHandlers: Record<string, (path: string, job: Job) => void> = {};


/** Asked first by whatever leads to a job or a report (workflow/viewerOnly.ts); a refusal is said. */
export function refused(what: string): boolean {
  const no = refusal(what);
  if (no) toast("warn", no);
  return !!no;
}

async function submitJob(req: JobRequest, autoOpen = true, showJobs = true): Promise<Job | null> {
  const home = ("project" in req ? req.project : undefined) ?? get().project?.path ?? null; // asked now: another project may be open once the job is accepted
  try {
    if (refused(req.kind.replace("_", " "))) return null;
    if (req.kind === "project_check") set({ checkError: null });
    if (req.kind === "project_check" && !(await previewRun(req))) return null;
    const job = await api.runJob(req);
    if (autoOpen) autoOpenJobs.add(job.id);
    startedIn.set(job.id, home);
    if (req.kind === "project_check") dismissEndedRun(req.project);
    rememberRun(job);
    set((s) => ({ jobs: [job, ...s.jobs.filter((j) => j.id !== job.id)], selectedJobId: job.id }));
    // Phase 18: a check shows its progress and Cancel in the Guide (Preflight takes the user there), not as a log
    if (showJobs && req.kind !== "project_check") setDockTab("jobs");
    log("info", `Started ${req.kind} job ${job.id}`, job.argv.join(" "));
    schedulePoll(400);
    return job;
  } catch (e) {
    if (req.kind === "project_check" && req.project)
      set({ checkError: { project: req.project, message: e instanceof Error ? e.message : String(e) } });
    reportError(`Could not start ${req.kind.replace("_", " ")}`, e);
    return null;
  } finally {
    // a trial is one run. After it, "Run checks" is about the project's own file again: it went on with the other one, and nothing on the button said so
    if (req.kind === "project_check" && req.inputs && Object.keys(req.inputs).length && get().project?.path === home) setRunOptions({ inputs: {}, baseline: null });
  }
}

export async function runProjectCheck(): Promise<void> {
  if (refused("project check")) return;
  await revalidateOpen(true); // rc2: the dialog and the run start from re-checked claims
  const s = get();
  if (!s.project) return;
  const o = s.runOptions;
  const req: JobRequest = { kind: "project_check", project: s.project.path };
  if (Object.keys(o.inputs).length) req.inputs = { ...o.inputs };
  if (o.baseline) req.baseline = o.baseline;
  if (o.no_tolerance) req.no_tolerance = true;
  await submitJob(req);
}

export async function runCompare(before: string, after: string): Promise<void> {
  if (refused("compare")) return; // the dialog stays
  set({ compareDialogOpen: false });
  await submitJob({ kind: "compare", before, after });
}

const reportWindows = new Map<string, Window>();
const reportResults = new Map<string, string>();

export async function runReport(result: string): Promise<void> {
  makeReport(result);
}

/**
 * Write an HTML report for a result and open it when done. Call from a click handler: the tab is opened at once (a
 * browser opens new tabs only on a user action) and pointed at the report when the job finishes.
 */
export function makeReport(result: string): void {
  // Phase 14 (rc6 W2/W3): every report is the Workbench's claim-stamped report, bound to the selected project and
  // to exactly the result snapshot on screen; the checker's raw HTML page is never produced or served.
  const s = get();
  const project = s.project?.path;
  const doc = s.docs.find((d) => d.source.path === result);
  if (refused("report")) return;
  if (!project) {
    toast("warn", "Open the project of this result to write a report", { detail: result });
    return;
  }
  const win = window.open("", "_blank");
  if (win) {
    win.document.title = "Writing report…";
    win.document.body.style.cssText = "background:#0d0f11;color:#9aa2ab;font:13px system-ui;padding:24px";
    win.document.body.textContent = `Writing the report for ${basename(result)} (ownership claim included)…`;
  }
  // the user asked for a report of this result: when it is not the project's current verification, that is an explicit
  // historical export (labelled); the server never prints a non-current result's verdicts otherwise (audit A05)
  const historical = s.stale[result]?.assessment?.status !== "current";
  api
    .reportBundle({ project, result, result_sha256: doc?.source.sha256 || undefined, historical })
    .then((r) => {
      set((st) => ({ docReports: { ...st.docReports, [result]: r.path } }));
      if (win && !win.closed) win.location.href = api.fileUrl(r.path);
      else toast("info", "Report written", { action: { label: "Open report", run: () => openReport(r.path) } });
    })
    .catch((e) => {
      win?.close();
      reportError("Report not written", e);
    });
}

export function openReport(path: string): void {
  window.open(api.fileUrl(path), "_blank", "noopener");
}

export function selectJob(id: string | null): void {
  set({ selectedJobId: id });
}

function schedulePoll(ms = 1000): void {
  if (pollTimer) clearTimeout(pollTimer);
  pollTimer = setTimeout(() => {
    pollTimer = null;
    void refreshJobs();
  }, ms);
}

export async function refreshJobs(): Promise<void> {
  let jobs: Job[];
  const known = knownRuns();
  try {
    jobs = await api.jobs();
  } catch (e) {
    if (get().jobs.some((j) => !jobDone(j))) schedulePoll(3000);
    if (jobsPrimed) log("warn", `Could not refresh jobs: ${errText(e).message}`);
    jobsPrimed = true;
    return;
  }
  // queued jobs have no start time yet: list them first
  const t = (j: Job) => (j.started_at ?? Number.POSITIVE_INFINITY);
  jobs = [...jobs].sort((a, b) => (t(b) === t(a) ? 0 : t(b) > t(a) ? 1 : -1));
  const finished: Job[] = [];
  for (const j of jobs) {
    if (!jobDone(j) || seenDoneJobs.has(j.id)) continue;
    seenDoneJobs.add(j.id);
    if (jobsPrimed && autoOpenJobs.has(j.id)) finished.push(j);
  }
  jobsPrimed = true;
  set({ jobs });
  void lookForEnds(missingRuns(jobs, known));
  if (jobs.some((j) => !jobDone(j))) schedulePoll(1000);
  for (const j of finished) void onJobFinished(j);
}

const lookedFor = new Set<string>();
/** Runs that the answering server does not know. A run whose result was written has finished, whatever became of its server; the server alone writes it. */
async function lookForEnds(missing: SeenRun[]): Promise<void> {
  for (const r of missing) {
    if (lookedFor.has(r.id)) continue; // the list is asked for every second; this answer is still on its way
    lookedFor.add(r.id);
    let there = false;
    if (r.result) {
      try {
        there = (await api.fsList(dirname(r.result))).entries.some((e) => e.path === r.result || e.name === basename(r.result!));
      } catch (e) {
        // no such folder: nothing was written. Any other answer says nothing about the run, which stays unsettled; without a server it is looked for again
        const status = e instanceof ApiError ? e.status : 0;
        if (status !== 404) {
          log("warn", `Whether the project check of ${projectWord(r.project)} wrote its result could not be looked up: ${errText(e).message}`, r.project);
          if (!status) lookedFor.delete(r.id);
          continue;
        }
      }
    }
    settleRun(r.id, there ? "finished" : "lost");
    log("warn", there ? `The project check of ${projectWord(r.project)} finished just before the server ended` : `The server ended during the project check of ${projectWord(r.project)}: no verdict`, r.project);
  }
  const ended = endedRuns();
  if (ended.map((r) => r.id).join() !== get().endedRuns.map((r) => r.id).join()) set({ endedRuns: ended });
}

/** The note about a project's last run was read, its result was opened, or the project is run again. */
export function dismissEndedRun(project: string): void {
  putAway(project);
  set({ endedRuns: get().endedRuns.filter((r) => r.project !== project) });
}

export function jobDone(j: Job): boolean {
  return j.state === "done" || j.state === "cancelled";
}

/** "project check", and whose it is when that is not the open project. */
function jobLabel(j: Job): string {
  const of = homeOf(j);
  return j.kind.replace("_", " ") + (of && of !== get().project?.path ? ` of ${projectWord(of)}` : "");
}
/** The project that a job works for: the one it names, else the one that was open when it was started here. */
const homeOf = (j: Job): string | null => projectOf(j) ?? startedIn.get(j.id) ?? null;

async function onJobFinished(j: Job): Promise<void> {
  autoOpenJobs.delete(j.id);
  const showJob = { label: "Show job", run: () => (selectJob(j.id), setDockTab("jobs")) };
  const win = reportWindows.get(j.id);
  reportWindows.delete(j.id);
  if (win && (j.verdict === "ERROR" || !j.outputs.html)) {
    win.document.title = "Report failed";
    win.document.body.textContent = `The report job ended without a report${j.error_reason ? `: ${j.error_reason}` : ""}. See the Jobs tab in the Workbench.`;
  }
  if (j.state === "cancelled") {
    toast("warn", `${jobLabel(j)} cancelled: no verdict`, { action: showJob });
    return;
  }
  if (j.verdict === "ERROR") {
    toast("error", `${jobLabel(j)} ended in ERROR${j.error_reason ? `: ${j.error_reason}` : ""}`, {
      detail: `exit code ${j.exit_code ?? "none"}`,
      action: showJob,
    });
    return;
  }
  if (j.kind === "report") {
    if (j.outputs.html) {
      const html = j.outputs.html;
      const result = reportResults.get(j.id) ?? (j.request as { result?: string } | undefined)?.result;
      if (result) set((s) => ({ docReports: { ...s.docReports, [result]: html } }));
      if (win && !win.closed) win.location.href = api.fileUrl(html);
      else toast("info", "Report written", { action: { label: "Open report", run: () => openReport(html) } });
    } else toast("error", "The report job finished without writing an HTML file", { action: showJob });
    return;
  }
  if (!j.outputs.result) {
    toast("error", `${jobLabel(j)} finished without a result file`, { action: showJob });
    return;
  }
  // visual review F9: what was finished for another project never replaces what the user is looking at. Phase 19 (B4): a comparison and a DFMA run neither
  const ofProject = j.kind === "project_check" ? projectOf(j) : null, home = homeOf(j), result = j.outputs.result;
  const elsewhere = () => {
    if (home === (get().project?.path ?? null)) return false;
    toast("info", `${j.kind.replace("_", " ")} finished${home ? ` for ${basename(home)}` : ""}, not the open project: not opened`, {
      action: { label: "Open result", run: () => void openEvidence(result) },
    });
    return true;
  };
  if (elsewhere()) return;
  if (j.kind === "dfma_check" || j.kind === "dfma_select" || j.kind === "dfma_fdm") {
    const h = resultHandlers["mcdfma"];
    if (h) h(j.outputs.result, j);
    toast(
      String(j.verdict) === "ERROR" ? "warn" : "info",
      j.kind === "dfma_fdm"
        ? "FDM screen finished: advisories only (never a verdict)"
        : String(j.verdict) === "ERROR"
          ? `DFMA diagnostic failed: ERROR`
          : `DFMA diagnostic finished: UNCERTIFIED (engine says ${j.engine_verdict ?? "nothing"}); not an engineering verdict`,
    );
    return;
  }
  const doc = await openEvidence(j.outputs.result, { quiet: true });
  if (elsewhere()) return; // the project was changed while the result was being read
  if (doc) {
    const v = j.verdict ?? doc.verdict.overall;
    // P13-E6 (lane Q): a comparison, or a run's embedded one, resting on a result this Workbench did not run
    const weak = (j.basis ?? []).filter((b) => b.provenance !== "run");
    const note = weak.length
      ? ` · ${weak.map((b) => `${b.role} ${basename(b.file)} is ${b.provenance}`).join(", ")}, so its comparison is shown as recorded`
      : "";
    // Phase 18: a check that did not pass leads to its finding, a run with a baseline to its comparison. A form that is
    // open, or another result chosen meanwhile, stays where it is, and a notification says that the check has finished.
    const leads = !!ofProject && get().activeDocPath === doc.source.path && get().rightTab !== "editor";
    const said = `${jobLabel(j)} finished — opened ${basename(j.outputs.result)}${note}`;
    if (leads && !weak.length) log(v === "FAIL" ? "warn" : "info", said);
    else toast(v === "FAIL" || weak.length ? "warn" : "info", said);
    if (leads) {
      setRightTab("findings");
      // nothing failed: with a comparison the check that changed, at its place; else the page that says what the passes cover
      const row = doc.comparison?.rows.find((r) => { const v = sidesOf(r); return v.before !== v.after; });
      const first = firstToOpen(doc.findings) ?? (row ? doc.findings.find((f) => f.requirement_id === row.id || (f.operation && `${f.procedure}/${f.operation}` === row.id)) : undefined);
      if (first) selectFinding(first.id);
      if (doc.comparison) setDockTab("compare");
    }
  }
}

// ------------------------------------------------------------------------------------------------ dialogs

export function openFileDialog(req: FileDialogRequest): void {
  set({ fileDialog: req });
}

export function closeFileDialog(): void {
  set({ fileDialog: null });
}

/** Open any supported file by extension. */
export async function openPaths(paths: string[]): Promise<void> {
  const steps = paths.filter((p) => /\.(step|stp)$/i.test(p));
  if (steps.length) await openStep(steps);
  for (const p of paths) {
    if (/\.toml$/i.test(p)) await openProject(p);
    else if (/\.json$/i.test(p)) await openEvidence(p);
    else if (/\.html?$/i.test(p)) openReport(p);
  }
}

export function openDialog(kind: "step" | "project" | "result" | "any"): void {
  const map = {
    step: { title: "Open STEP model", kinds: ["step"], multi: true, confirmLabel: "Open model" },
    project: { title: "Open project", kinds: ["toml"], multi: false, confirmLabel: "Open project" },
    result: { title: "Open result or comparison", kinds: ["json"], multi: false, confirmLabel: "Open result" },
    any: { title: "Open", kinds: ["step", "toml", "json", "html"], multi: true, confirmLabel: "Open" },
  } as const;
  const m = map[kind];
  openFileDialog({ ...m, kinds: [...m.kinds], onPick: (paths) => void openPaths(paths) });
}

export async function uploadAndOpen(files: File[]): Promise<void> {
  const paths: string[] = [];
  for (const f of files) {
    if (/\.toml$/i.test(f.name)) {
      toast(
        "warn",
        `${f.name}: a project must be opened in place (its inputs resolve relative to its folder). Use Open project.`,
      );
      continue;
    }
    if (!/\.(step|stp|json)$/i.test(f.name)) {
      toast("warn", `${f.name}: not a STEP model or result JSON`);
      continue;
    }
    try {
      const r = await api.upload(f);
      log("info", `Imported ${f.name}`, r.path);
      paths.push(r.path);
    } catch (e) {
      reportError(`Could not import ${f.name}`, e);
    }
  }
  if (paths.length) await openPaths(paths);
}

export function openExample(
  ex: ExampleEntry,
  what?: { result?: string; project?: boolean; step?: boolean; comparison?: boolean },
): void {
  // chips open the shipped files for viewing; the server refuses any write into them (phase13/SPEC.md J5)
  if (what?.result) void openEvidence(what.result);
  else if (what?.comparison && ex.files.comparison) void openEvidence(ex.files.comparison);
  else if (what?.project && ex.files.project) void openProject(ex.files.project);
  else if (what?.step && ex.files.step.length) void openStep(ex.files.step, { alone: true }); // the user chose this very file of a sample
  else void openExampleCopy(ex);
}

/** phase 13 (J5): the example's main action opens a working copy, so runs, saves and stacks never touch the original. */
export async function openExampleCopy(ex: ExampleEntry): Promise<void> {
  if (!mayLeave("Open an example")) return;
  try {
    const copy = await api.exampleCopy(ex.id);
    const ws = await import("../stacks/store");
    if (ex.kind === "stacks") {
      ws.setWorkspace("stacks");
      await ws.openFolder(copy.folder);
    } else {
      ws.setWorkspace("model");
      if (copy.files.project) await openProject(copy.files.project);
      else if (copy.files.step.length) await openStep(copy.files.step, { alone: true });
    }
    toast("info", `Opened your own copy of “${ex.title}”. The shipped sample is unchanged.`, { detail: copy.folder });
  } catch (e) {
    reportError(`Could not copy the example ${ex.title}`, e);
  }
}

export function setPaletteOpen(open: boolean): void {
  set({ paletteOpen: open, contextMenu: null });
}

export function setCompareDialogOpen(open: boolean): void {
  set({ compareDialogOpen: open });
}

export function screenshot(): void {
  const v = getViewer();
  if (!v) return;
  try {
    const url = v.screenshot();
    const a = document.createElement("a");
    a.href = url;
    a.download = `motioncheck-${new Date().toISOString().replace(/[:.]/g, "-")}.png`;
    a.click();
  } catch (e) {
    reportError("Screenshot failed", e);
  }
}

// Dev only: a hot update of the store reloads the page (the viewer keeps state the new store would not know).
if (import.meta.hot) import.meta.hot.accept(() => location.reload());
