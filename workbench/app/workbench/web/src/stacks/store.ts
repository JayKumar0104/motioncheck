/**
 * Stacks workspace store (phase13/SPEC.md S6, S7). Lead-owned.
 *
 * The server is the calculator: every edit of the draft is sent to /api/stacks/compute (debounced) and the screen shows
 * that recomputation; Save writes the file; the saved file is recomputed again on reopen (J3). Nothing here decides an
 * outcome, and nothing here feeds the MotionCheck verdicts, Findings, Compare or the report (J2).
 */
import { create } from "zustand";
import { api, ApiError } from "../api";
import { dirname } from "../format";
import { toast } from "../store";
import { describeTolerance, splitStored, type LenUnit } from "./decimal";
import type { StackCompute, StackDimensionModel, StackDoc, StackList, StackModel, StackTermModel } from "./types";

export type Workspace = "model" | "stacks";

export interface StacksState {
  workspace: Workspace;
  folder: string | null;
  list: StackList | null;
  listError: string | null;
  doc: StackDoc | null;
  draft: StackModel | null;
  compute: StackCompute | null;
  dirty: boolean;
  computing: boolean;
  saving: boolean;
  unit: LenUnit;
  selected: number | null;
  error: string | null;
  newOpen: boolean;
}

export const useStacks = create<StacksState>()(() => ({
  workspace: "model",
  folder: null,
  list: null,
  listError: null,
  doc: null,
  draft: null,
  compute: null,
  dirty: false,
  computing: false,
  saving: false,
  unit: ((typeof localStorage !== "undefined" && localStorage.getItem("mc.stackUnit")) as LenUnit) || "mm",
  selected: null,
  error: null,
  newOpen: false,
}));

const get = useStacks.getState;
const set = useStacks.setState;

const msg = (e: unknown) => (e instanceof ApiError || e instanceof Error ? e.message : String(e));

export function setWorkspace(w: Workspace): void {
  set({ workspace: w });
}

export function setUnit(u: LenUnit): void {
  if (typeof localStorage !== "undefined") localStorage.setItem("mc.stackUnit", u);
  set({ unit: u });
}

/** The folder whose stacks/ the workspace shows: a project folder (the open project's, by default). */
export async function openFolder(folder: string | null): Promise<void> {
  if (get().dirty && !confirmDiscard()) return;
  set({ folder, list: null, listError: null, doc: null, draft: null, compute: null, dirty: false, selected: null });
  if (folder) await refreshList();
}

/** Re-read the open stack and the list when the window regains focus (a file edited outside the Workbench). */
export async function refreshFromDisk(): Promise<void> {
  const { doc, dirty, workspace, error } = get();
  if (workspace !== "stacks") return;
  await refreshList();
  if (dirty && (error || !get().compute)) void computeNow();      // recompute a draft after an outage (lane Q D3)
  if (doc && !dirty) {
    try {
      const nd = await api.stackDoc(doc.path);
      if (nd.sha256 !== doc.sha256 || JSON.stringify(nd.record) !== JSON.stringify(doc.record)) {
        set({ doc: nd, draft: nd.model ? withModes(nd.model) : null, compute: nd.compute });
      }
    } catch (e) {
      // Phase 14 (rc6 K2): the open file is gone or unreadable. Never keep showing its outcome or "matches the file
      // on disk": drop the computed outcome and the record, and keep the content only as an unsaved draft.
      if (get().doc?.path === doc.path)
        set((st) => ({
          doc: { ...doc, record: null, sha256: "" },
          compute: null,
          dirty: st.draft != null,
          error: `${doc.path.split("/").pop()} is missing or unreadable on disk: no outcome is shown; the content is kept only as an unsaved draft (${msg(e)})`,
        }));
    }
  }
}

export async function refreshList(): Promise<void> {
  const folder = get().folder;
  if (!folder) return;
  try {
    const list = await api.stackList(folder);
    if (get().folder === folder) set({ list, listError: null });
  } catch (e) {
    set({ listError: msg(e) });
  }
}

export function confirmDiscard(): boolean {
  return window.confirm("Discard the unsaved changes to this stack?");
}

export async function openStack(path: string): Promise<void> {
  if (get().dirty && get().doc?.path !== path && !confirmDiscard()) return;
  try {
    const doc = await api.stackDoc(path);
    const folder = doc.folder;
    set({
      doc,
      draft: doc.model ? withModes(doc.model) : null,
      compute: doc.compute,
      dirty: false,
      error: null,
      selected: null,
      folder,
    });
    // always: the file may have changed on disk since the list was computed (the list must never contradict the editor)
    void refreshList();
  } catch (e) {
    set({ error: msg(e) });
    toast("error", `Could not open the stack: ${msg(e)}`);
  }
}

/** Open a stack file chosen anywhere: its project folder becomes the workspace folder. */
export async function openStackFile(path: string): Promise<void> {
  if (path.endsWith(".stack.toml")) {
    const folder = dirname(dirname(path));
    await openFolder(folder);
    await openStack(path);
  } else {
    await openFolder(dirname(path));
  }
}

function withModes(m: StackModel): StackModel {
  return {
    ...m,
    dimensions: (m.dimensions || []).map((d) => ({ ...d, _mode: d._mode ?? guessMode(d) })),
    terms: m.terms || [],
  };
}

function guessMode(d: StackDimensionModel): StackDimensionModel["_mode"] {
  const n = splitStored(d.nominal);
  const lo = splitStored(d.lower);
  const hi = splitStored(d.upper);
  if (!n || !lo || !hi || n.unit !== lo.unit || n.unit !== hi.unit) return "limits";
  const t = describeTolerance(n.num, lo.num, hi.num);
  if (!t) return "limits";
  if (t.kind === "symmetric") return "symmetric";
  return t.plus.startsWith("-") || t.minus.startsWith("-") ? "limits" : "deviations";
}

let seq = 0;
let timer: ReturnType<typeof setTimeout> | null = null;

/** Change the draft; the server recomputes after a short pause (every number shown is the server's). */
export function updateDraft(fn: (m: StackModel) => StackModel): void {
  const d = get().draft;
  if (!d) return;
  set({ draft: fn(structuredClone(d)), dirty: true });
  scheduleCompute();
}

function scheduleCompute(): void {
  if (timer) clearTimeout(timer);
  timer = setTimeout(() => void computeNow(), 160);
}

export async function computeNow(): Promise<void> {
  const d = get().draft;
  if (!d) return;
  const my = ++seq;
  set({ computing: true });
  try {
    const c = await api.stackCompute(d, get().doc?.path ?? null);
    if (my === seq) set({ compute: c, computing: false, error: null });
  } catch (e) {
    // lane Q D3: a result that was not computed for this draft must not stay beside it
    if (my === seq) set({ compute: null, computing: false, error: msg(e) });
  }
}

export async function saveStack(): Promise<boolean> {
  const { doc, draft } = get();
  if (!doc || !draft) return false;
  if (doc.read_only) {
    toast("warn", doc.read_only);
    return false;
  }
  set({ saving: true });
  try {
    const nd = await api.stackSave(doc.path, draft, doc.sha256);
    set({ doc: nd, draft: nd.model ? withModes(mergeModes(nd.model, draft)) : draft, compute: nd.compute, dirty: false, saving: false });
    void refreshList();
    toast("info", `Saved ${nd.path.split("/").pop()} (the previous text is kept in history/)`);
    return true;
  } catch (e) {
    set({ saving: false });
    toast("error", `Not saved: ${msg(e)}`);
    return false;
  }
}

function mergeModes(m: StackModel, draft: StackModel): StackModel {
  const modes = new Map(draft.dimensions.map((d) => [d.name, d._mode]));
  return { ...m, dimensions: m.dimensions.map((d) => ({ ...d, _mode: modes.get(d.name) })) };
}

export function revertStack(): void {
  const doc = get().doc;
  if (!doc) return;
  set({ draft: doc.model ? withModes(doc.model) : null, compute: doc.compute, dirty: false });
}

export async function recordStack(): Promise<void> {
  const { doc, dirty } = get();
  if (!doc) return;
  if (dirty) {
    toast("warn", "Save the stack first: a record binds the file on disk, not the unsaved draft.");
    return;
  }
  try {
    const r = await api.stackRecord(doc.path);
    set({ doc: { ...doc, record: r.status } });
    toast("info", `Calculation recorded: ${r.record.split("/").pop()}`);
  } catch (e) {
    toast("error", `Not recorded: ${msg(e)}`);
  }
}

export async function newStack(id: string, title: string): Promise<boolean> {
  const folder = get().folder;
  if (!folder) return false;
  try {
    const doc = await api.stackNew(folder, id, title);
    await refreshList();
    set({ newOpen: false });
    await openStack(doc.path);
    return true;
  } catch (e) {
    toast("error", `Could not create the stack: ${msg(e)}`);
    return false;
  }
}

export async function deleteStack(path: string): Promise<void> {
  if (!window.confirm("Move this stack to the project's history folder? (It is not erased; the file is kept in history/.)"))
    return;
  try {
    const r = await api.stackDelete(path);
    if (get().doc?.path === path) set({ doc: null, draft: null, compute: null, dirty: false });
    await refreshList();
    toast("info", `Moved to ${r.kept_as.split("/").pop()}`);
  } catch (e) {
    toast("error", `Not deleted: ${msg(e)}`);
  }
}

export function setNewOpen(v: boolean): void {
  set({ newOpen: v });
}

export function select(i: number | null): void {
  set({ selected: i });
}

// ------------------------------------------------------------------------------------------------ draft edits

export function uniqueName(base: string, taken: string[]): string {
  let b = base.toLowerCase().replace(/[^a-z0-9_]+/g, "_").replace(/^_+|_+$/g, "") || "dim";
  if (!/^[a-z]/.test(b)) b = "d_" + b;
  b = b.slice(0, 40);
  if (!taken.includes(b)) return b;
  let i = 2;
  while (taken.includes(`${b}_${i}`)) i++;
  return `${b}_${i}`;
}

/** A new dimension and its +1 term (the designer sets the sign, values and source). Nothing is pre-filled. */
export function addDimension(): void {
  updateDraft((m) => {
    const name = uniqueName("dim", m.dimensions.map((d) => d.name));
    // the evidence kind starts unchosen: never record "drawing" evidence nobody picked (lane Q D14)
    m.dimensions.push({ name, title: "", nominal: "", lower: "", upper: "", source: { kind: null, ref: "", revision: "" }, _mode: "symmetric" });
    m.terms.push({ dimension: name, coefficient: "+1" });
    return m;
  });
  const n = get().draft?.terms.length ?? 1;
  set({ selected: n - 1 });
}

export function addConstant(): void {
  updateDraft((m) => {
    m.terms.push({ constant: "", source: { kind: null, ref: "", revision: "" } });
    return m;
  });
  const n = get().draft?.terms.length ?? 1;
  set({ selected: n - 1 });
}

/** Remove a term; its dimension goes too when no other term uses it. */
export function removeTerm(i: number): void {
  updateDraft((m) => {
    const t = m.terms[i];
    m.terms.splice(i, 1);
    if (t?.dimension && !m.terms.some((x) => x.dimension === t.dimension))
      m.dimensions = m.dimensions.filter((d) => d.name !== t.dimension);
    return m;
  });
  set({ selected: null });
}

export function moveTerm(i: number, dir: -1 | 1): void {
  updateDraft((m) => {
    const j = i + dir;
    if (j < 0 || j >= m.terms.length) return m;
    [m.terms[i], m.terms[j]] = [m.terms[j], m.terms[i]];
    return m;
  });
  set({ selected: i + dir });
}

export function setTerm(i: number, patch: Partial<StackTermModel>): void {
  updateDraft((m) => {
    m.terms[i] = { ...m.terms[i], ...patch };
    return m;
  });
}

/** The range-entry mode is a display preference: switching it changes nothing in the file (lane Q D13). */
export function setEntryMode(name: string, mode: StackDimensionModel["_mode"]): void {
  const d = get().draft;
  if (!d) return;
  set({ draft: { ...d, dimensions: d.dimensions.map((x) => (x.name === name ? { ...x, _mode: mode } : x)) } });
}

export function setDimension(name: string, patch: Partial<StackDimensionModel>): void {
  updateDraft((m) => {
    const k = m.dimensions.findIndex((d) => d.name === name);
    if (k < 0) return m;
    const next = { ...m.dimensions[k], ...patch };
    if (patch.name && patch.name !== name) {
      // a rename follows through the terms that use the dimension
      m.terms = m.terms.map((t) => (t.dimension === name ? { ...t, dimension: patch.name } : t));
    }
    m.dimensions[k] = next;
    return m;
  });
}

export function useProjectFolder(projectPath: string | null | undefined): string | null {
  return projectPath ? dirname(projectPath) : null;
}
