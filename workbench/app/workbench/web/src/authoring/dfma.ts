/**
 * DFMA store (phase12/SPEC.md 5): the project's sidecar (NAME.dfma.toml), the open mcdfma result, the joint wizard.
 * Every verdict comes from an mcdfma result JSON; the wizard's proposals come from mcdfma's own coaxial feature
 * extraction and are confirmed by the user before anything is written.
 */
import { create } from "zustand";
import { api } from "../api";
import type { Job } from "../contract";
import { refused, reportError, resultHandlers, setRightTab, startJob, toast, useStore } from "../store";
import { basename } from "../format";
import { useAuthoring, reloadAuthoring } from "./store";
import type { DfmaDoc, DfmaView } from "./types";

export interface ProfileRow {
  selector: string;
  solid: string;
  type: string;
  s?: number;
  s0?: number;
  s1?: number;
  r?: number;
  facing?: string;
  internal?: boolean;
  covers_axis?: boolean;
  [k: string]: unknown;
}

export interface Proposal {
  seat: ProfileRow | null;
  layers: { part: string; solid: string; hole: ProfileRow; entry: ProfileRow | null; exit: ProfileRow | null }[];
  female: { part: string; solid: string; pilot: ProfileRow; entry: ProfileRow | null; bottom: ProfileRow | null; kind: string } | null;
  notes: string[];
  ambiguities: string[];
  label: string;
}

export interface Profile {
  axis: { point_mm: number[]; direction: number[] };
  screw: { solid: string; selector: string; shank_radius_mm: number; head_radius_mm: number; s_head_top: number; s_bearing: number | null; s_tip: number };
  span_mm: [number, number];
  probe_radius_mm: number;
  rows: ProfileRow[];
}

export interface Wizard {
  screwSolid: string | null;
  profile: Profile | null;
  proposal: Proposal | null;
  id: string;
  fastener: string;
  requirements: Record<string, string>;
  reqSource: { kind: string; ref: string };
  busy: boolean;
  error: string | null;
}

export interface DfmaState {
  status: Awaited<ReturnType<typeof api.dfmaStatus>> | null;
  doc: DfmaDoc | null;
  view: DfmaView | null;
  activeJoint: string | null;
  wizard: Wizard | null;
  screwForm: Record<string, unknown> | null;
}

export const useDfma = create<DfmaState>()(() => ({
  status: null,
  doc: null,
  view: null,
  activeJoint: null,
  wizard: null,
  screwForm: null,
}));
const get = useDfma.getState;
const set = useDfma.setState;
// N0: what is filled in here, and what was read, is for the project that was open
useAuthoring.subscribe((s, before) => {
  if (s.doc?.path !== before.doc?.path) set({ doc: null, view: null, activeJoint: null, wizard: null, screwForm: null });
});

function sidecarFor(projectPath: string): string {
  return projectPath.replace(/\.toml$/, ".dfma.toml");
}

export async function refreshDfma(): Promise<void> {
  const pdoc = useAuthoring.getState().doc;
  try {
    if (!get().status) set({ status: await api.dfmaStatus() });
    if (pdoc) set({ doc: await api.dfmaDoc(sidecarFor(pdoc.path)) });
  } catch (e) {
    reportError("Could not read the DFMA file", e);
  }
}

export async function openDfmaResult(path: string, quiet = false): Promise<void> {
  try {
    const view = await api.dfmaResult(path);
    set({ view, activeJoint: get().activeJoint ?? view.joints[0]?.id ?? null });
    if (!quiet) setRightTab("fasteners");
  } catch (e) {
    reportError(`Could not open the DFMA result ${basename(path)}`, e);
  }
}

resultHandlers["mcdfma"] = (path: string, _job: Job) => void openDfmaResult(path);
resultHandlers["mcdfma-quiet"] = (path: string) => void openDfmaResult(path, true);

export function selectJoint(id: string): void {
  set({ activeJoint: id });
  const j = get().view?.joints.find((x) => x.id === id);
  const solid = j?.axis?.screw_solid ? `@1:${j.axis.screw_solid}` : null;
  if (solid) {
    const keys = useStore.getState().model?.info.solids.map((s) => s.key) ?? [];
    if (keys.includes(solid)) import("../store").then((m) => m.fitKeys([solid]));
  }
}

// ------------------------------------------------------------------------------------------------ wizard

export function startWizard(): void {
  const doc = get().doc;
  const screws = Object.keys(doc?.screws ?? {});
  set({
    wizard: {
      screwSolid: null,
      profile: null,
      proposal: null,
      id: `joint_${Object.keys(doc?.joints ?? {}).length + 1}`,
      fastener: screws[0] ?? "",
      requirements: { min_bottom_clearance_mm: "", min_overlap_mm: "", min_engagement_mm: "", min_head_recess_mm: "" },
      reqSource: { kind: "", ref: "" },
      busy: false,
      error: null,
    },
  });
}

export function cancelWizard(): void {
  set({ wizard: null });
}

export function patchWizard(p: Partial<Wizard>): void {
  const w = get().wizard;
  if (w) set({ wizard: { ...w, ...p } });
}

export async function profileScrew(solid: string): Promise<void> {
  const m = useStore.getState().model;
  const w = get().wizard;
  if (!m || !w) return;
  patchWizard({ screwSolid: solid, busy: true, error: null });
  try {
    const r = await api.dfmaProfile(m.info.model_id, solid);
    const label = m.info.solids.find((s) => s.key === solid)?.label ?? "screw";
    patchWizard({ profile: r.profile, proposal: r.proposal, busy: false, id: `${label.replace(/[^a-z0-9_]/gi, "_").toLowerCase()}_joint` });
  } catch (e) {
    patchWizard({ busy: false, error: e instanceof Error ? e.message : String(e) });
  }
}

export async function saveWizard(): Promise<boolean> {
  const w = get().wizard;
  const pdoc = useAuthoring.getState().doc;
  if (!w || !w.profile || !w.proposal || !pdoc) return false;
  const req: Record<string, unknown> = { source: w.reqSource };
  for (const [k, v] of Object.entries(w.requirements)) if (v.trim()) req[k] = Number(v);
  patchWizard({ busy: true, error: null });
  try {
    const res = await api.dfmaApply({
      path: sidecarFor(pdoc.path),
      project_path: pdoc.path,
      base_sha256: get().doc?.sha256 ?? undefined,
      commit: true,
      action: {
        op: "put_joint",
        spec: { id: w.id, fastener: w.fastener, seat: w.proposal.seat, layers: w.proposal.layers, female: w.proposal.female, requirements: req },
        profile: w.profile,
      },
    });
    if (res.document) set({ doc: res.document });
    toast("info", `Saved joint ${w.id} to ${basename(sidecarFor(pdoc.path))}`);
    set({ wizard: null });
    await reloadAuthoring();
    return true;
  } catch (e) {
    patchWizard({ busy: false, error: e instanceof Error ? e.message : String(e) });
    return false;
  }
}

export async function saveScrew(spec: Record<string, unknown>): Promise<boolean> {
  const pdoc = useAuthoring.getState().doc;
  if (!pdoc) return false;
  try {
    const res = await api.dfmaApply({
      path: sidecarFor(pdoc.path),
      project_path: pdoc.path,
      base_sha256: get().doc?.sha256 ?? undefined,
      commit: true,
      action: { op: "put_screw", spec },
    });
    if (res.document) set({ doc: res.document, screwForm: null });
    toast("info", `Saved screw ${String(spec.id)}`);
    await reloadAuthoring();
    return true;
  } catch (e) {
    reportError("Screw not saved", e);
    return false;
  }
}

export async function deleteJoint(id: string): Promise<void> {
  const pdoc = useAuthoring.getState().doc;
  if (!pdoc) return;
  try {
    const res = await api.dfmaApply({ path: sidecarFor(pdoc.path), project_path: pdoc.path, base_sha256: get().doc?.sha256 ?? undefined, commit: true, action: { op: "delete_joint", id } });
    if (res.document) set({ doc: res.document });
    toast("info", `Deleted joint ${id}`);
  } catch (e) {
    reportError("Joint not deleted", e);
  }
}

export async function runDfma(): Promise<void> {
  if (refused("dfma check")) return;
  const pdoc = useAuthoring.getState().doc;
  if (!pdoc?.dfma) return;
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..*/, "Z");
  const dir = pdoc.path.replace(/[^/]+$/, "") + "results/";
  const over = useStore.getState().runOptions.inputs;
  const cad_inputs = Object.keys(over).length ? pdoc.inputs.map((i) => over[i.role] ?? i.file) : undefined;
  await startJob({ kind: "dfma_check", project: pdoc.dfma, out: `${dir}${stamp}-dfma.json`, ...(cad_inputs ? { cad_inputs } : {}) } as never);
}

export async function saveSelection(sel: Record<string, unknown>, run: boolean): Promise<void> {
  if (run && refused("dfma select")) return;
  const pdoc = useAuthoring.getState().doc;
  if (!pdoc?.dfma) return;
  try {
    const r = await api.dfmaSelection(pdoc.dfma, sel, true);
    await refreshDfma();
    if (run) {
      const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..*/, "Z");
      const dir = pdoc.path.replace(/[^/]+$/, "") + "results/";
      await startJob({ kind: "dfma_select", project: r.path, out: `${dir}${stamp}-selection.json` });
    }
  } catch (e) {
    reportError("Selection not saved", e);
  }
}

/** Re-bind a joint on the loaded model (a revision moved a declared feature): re-measure the stack along the same
 * screw and prefill the wizard with the joint's id, fastener and requirements; the user confirms and saves. */
export async function rebindJoint(id: string): Promise<void> {
  const doc = get().doc;
  const j = doc?.joints[id] as Record<string, unknown> | undefined;
  const cj = doc?.cad_joints[id] as { axis?: { screw?: string } } | undefined;
  const sel = cj?.axis?.screw;
  const m = useStore.getState().model;
  if (!j || !sel || !m) {
    toast("warn", "This joint has no modelled-screw axis to re-measure; edit it in the DFMA file");
    return;
  }
  const solid = m.info.solids.find((s) => s.path === sel || s.selector === sel || s.label === sel)?.key;
  if (!solid) {
    toast("warn", `The screw ${sel} is not in the loaded model`);
    return;
  }
  startWizard();
  const req = (j.requirements ?? {}) as Record<string, unknown>;
  const src = (req.source ?? { kind: "", ref: "" }) as { kind: string; ref: string };
  const reqs: Record<string, string> = {};
  for (const k of ["min_bottom_clearance_mm", "min_overlap_mm", "min_engagement_mm", "min_head_recess_mm"])
    reqs[k] = req[k] != null ? String(req[k]) : "";
  await profileScrew(solid);
  patchWizard({ id, fastener: String(j.fastener ?? ""), requirements: reqs, reqSource: { kind: src.kind ?? "", ref: src.ref ?? "" } });
  toast("info", `Re-measured the stack of ${id} on the loaded model: confirm the roles and save (same requirements)`);
}

/** P12-E4: how a quarantined engine's word is shown. Never a bare verdict: always "UNCERTIFIED · engine X". */
export function uncertifiedLabel(engineVerdict: unknown, compact = false): string {
  const w = ["PASS", "FAIL", "INCONCLUSIVE", "ERROR"].includes(String(engineVerdict)) ? String(engineVerdict) : "none";
  return compact ? `UNCERTIFIED · ${w === "INCONCLUSIVE" ? "INCONCL." : w}` : `UNCERTIFIED · engine ${w}`;
}
