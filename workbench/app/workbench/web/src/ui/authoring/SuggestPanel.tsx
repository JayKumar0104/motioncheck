/**
 * Suggested checks from recognized geometry (phase12/SPEC.md 4; I4). Lane C's deterministic B-rep recognizer lists
 * holes, screws, hole groups, PCB patterns, hinges, slides and contact surfaces; each suggestion is a draft for a form.
 * A suggestion is never a requirement: "Create check" opens the form with the geometry filled in and every engineering
 * value (floor, stroke, limits) left for the user, who reviews and saves it.
 */
import { useEffect, useState } from "react";
import { ChevronRight, Eye, ScanSearch, Sparkles } from "lucide-react";
import { api } from "../../api";
import { profileScrew, startWizard } from "../../authoring/dfma";
import { startNew, useAuthoring } from "../../authoring/store";
import type { FacePair, FeatureBase, FeatureReport, FormId, PartRef, Spec, Suggestion } from "../../authoring/types";
import { fitKeys, reportError, setRightTab, setSelection, toast, useStore } from "../../store";
import { Button, EmptyState, SectionLabel, Spinner, cx } from "../controls/controls";

const cache = new Map<string, FeatureReport>();

function confTone(c: string): string {
  return c === "definite" ? "mc-chip--ok" : c === "probable" ? "" : "mc-chip--warn";
}

export function SuggestPanel() {
  const model = useStore((s) => s.model);
  const doc = useAuthoring((s) => s.doc);
  const [rep, setRep] = useState<FeatureReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const id = model?.info.model_id ?? null;
  useEffect(() => {
    setRep(id ? cache.get(id) ?? null : null);
    setErr(null);
  }, [id]);
  const run = async () => {
    if (!id) return;
    // Phase 17 (P7): a report belongs to the model it was asked for; it is kept for that model and shown only there
    const current = () => useStore.getState().model?.info.model_id === id;
    setBusy(true);
    setErr(null);
    try {
      const r = await api.features(id);
      cache.set(id, r);
      if (current()) setRep(r);
    } catch (e) {
      if (current()) setErr(e instanceof Error ? e.message : String(e));
    } finally {
      if (current()) setBusy(false);
    }
  };
  useEffect(() => {
    setBusy(false);
    if (id && !cache.get(id)) void run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);
  if (!model)
    return (
      <EmptyState icon={ScanSearch} title="Feature recognition" compact>
        Load a STEP model (or open a project) to recognize holes, screws, mounting patterns, hinges and slides.
      </EmptyState>
    );
  return (
    <div className="mc-suggest">
      <div className="mc-suggest__head">
        <div className="row">
          <Sparkles size={13} aria-hidden />
          <strong className="small">Recognized geometry</strong>
          <span className="spacer" />
          <Button size="sm" variant="ghost" busy={busy} onClick={() => void run()}>
            {rep ? "Re-run" : "Recognize"}
          </Button>
        </div>
        <div className="faint small">
          Exact B-rep recognition (never the display mesh). Inferred geometry is not engineering intent: confirm every check you create.
        </div>
      </div>
      {busy && !rep && (
        <div className="mc-hint small faint">
          <Spinner size={11} /> recognizing…
        </div>
      )}
      {err && <div className="mc-error-box small">{err}</div>}
      {rep && <Report rep={rep} canCreate={!!doc} />}
    </div>
  );
}

function Report({ rep, canCreate }: { rep: FeatureReport; canCreate: boolean }) {
  const sug = rep.suggestions ?? [];
  const classes: [string, FeatureBase[]][] = [
    ["Holes", rep.holes],
    ["Hole groups", rep.hole_groups],
    ["Screws", rep.screw_candidates],
    ["PCB patterns", rep.pcb_patterns],
    ["Hinge candidates", rep.hinge_candidates],
    ["Slide candidates", rep.slide_candidates],
    ["Contact surfaces", rep.mounting_surfaces],
  ];
  return (
    <>
      <div className="mc-suggest__counts small">
        {classes.map(([k, v]) => (
          <span key={k} className="mc-chip">
            {k} {v.length}
          </span>
        ))}
        {rep.unsupported.length > 0 && (
          <span className="mc-chip mc-chip--warn" data-tip="Faces of other surface types are listed, never fitted">
            unsupported faces {rep.unsupported.length}
          </span>
        )}
        <span className="faint">{rep.seconds.toFixed(2)} s</span>
      </div>
      {rep.truncated && <div className="mc-error-box small">Recognition stopped at its time budget: the lists are incomplete ({rep.notes.join("; ")}).</div>}
      <SectionLabel>Suggested checks ({sug.length})</SectionLabel>
      {!canCreate && <div className="mc-hint small faint">Create or open a project to turn a suggestion into a check.</div>}
      {sug.map((s) => (
        <SuggestionRow key={s.id} s={s} canCreate={canCreate} />
      ))}
      {classes.map(([k, v]) =>
        v.length ? (
          <details key={k} className="mc-featclass">
            <summary className="small">
              {k} ({v.length})
            </summary>
            {v.map((f) => (
              <FeatureRow key={f.id} f={f} />
            ))}
          </details>
        ) : null,
      )}
    </>
  );
}

function featureSolids(f: FeatureBase): string[] {
  const out = new Set<string>();
  for (const k of ["solid", "board"]) if (typeof f[k] === "string") out.add(f[k] as string);
  for (const k of ["solids"]) if (Array.isArray(f[k])) for (const x of f[k] as string[]) out.add(x);
  if (Array.isArray(f.members)) for (const m of f.members as { solid?: string }[]) if (m.solid) out.add(m.solid);
  if (Array.isArray(f.mounts)) for (const m of f.mounts as { solid?: string }[]) if (m.solid) out.add(m.solid);
  if (typeof f.screw === "string") out.add(f.screw);
  return [...out];
}

function show(solids: string[], faces: { solid: string; face_index: number }[]) {
  const keys = new Set(useStore.getState().model?.info.solids.map((s) => s.key) ?? []);
  const sol = solids.filter((k) => keys.has(k));
  setSelection({ solids: faces.length ? [] : sol, faces: faces.filter((f) => keys.has(f.solid)) }, false);
  if (sol.length) fitKeys(sol);
}

function FeatureRow({ f }: { f: FeatureBase }) {
  const d = f.diameter_mm as number | undefined;
  const text =
    (typeof f.kind === "string" ? `${f.kind} ` : "") +
    (d ? `Ø${d.toFixed(3)} ` : "") +
    (typeof f.depth_mm === "number" ? `depth ${(f.depth_mm as number).toFixed(3)} ` : "") +
    (f.counterbore ? "counterbore " : "") +
    (f.countersink ? "countersink " : "") +
    (typeof f.head === "string" ? `head ${f.head} ` : "") +
    (typeof f.length_mm === "number" ? `L ${(f.length_mm as number).toFixed(2)} ` : "") +
    (typeof f.radial_gap_mm === "number" ? `gap ${(f.radial_gap_mm as number).toFixed(3)} ` : "") +
    (typeof f.area_mm2 === "number" ? `${(f.area_mm2 as number).toFixed(2)} mm² ` : "");
  const faces = Array.isArray(f.faces) && typeof f.solid === "string" ? (f.faces as number[]).map((i) => ({ solid: f.solid as string, face_index: i })) : [];
  return (
    <div className="mc-featrow small" data-tip={(f.reasons ?? []).join("\n")}>
      <button type="button" className="mc-link-btn" onClick={() => show(featureSolids(f), faces)} aria-label={`Show ${f.id}`}>
        <Eye size={11} />
      </button>
      <span className="mono ellipsis">{f.id.replace(/^[a-z_]+:/, "")}</span>
      <span className="faint ellipsis">{text}</span>
      <span className={cx("mc-chip", confTone(f.confidence))}>{f.confidence}</span>
    </div>
  );
}

function SuggestionRow({ s, canCreate }: { s: Suggestion; canCreate: boolean }) {
  const [open, setOpen] = useState(false);
  const solids = s.parts.flatMap((p) => p.solids.filter((x) => x !== "*"));
  const faces = s.faces.map((f) => ({ solid: f.solid, face_index: f.face_index }));
  return (
    <div className="mc-sugrow">
      <div className="row">
        <button type="button" className="mc-link-btn" onClick={() => setOpen(!open)} aria-label={open ? "Collapse" : "Expand"}>
          <ChevronRight size={12} style={{ transform: open ? "rotate(90deg)" : undefined }} />
        </button>
        <span className="small ellipsis" data-tip={s.title}>
          {s.title}
        </span>
        <span className="spacer" />
        <span className={cx("mc-chip", confTone(s.confidence))} data-tip={s.label}>
          {s.confidence}
        </span>
      </div>
      {open && (
        <div className="mc-sugrow__body small">
          <div className="faint">{s.label}</div>
          {s.reasons.map((r, i) => (
            <div key={i}>• {r}</div>
          ))}
          {s.ambiguities.map((r, i) => (
            <div key={i} className="mc-text-warn">
              ? {r}
            </div>
          ))}
        </div>
      )}
      <div className="row mc-sugrow__actions">
        <Button size="sm" variant="ghost" icon={Eye} onClick={() => show(solids, faces)}>
          Show
        </Button>
        <Button size="sm" disabledReason={!canCreate ? "Create or open a project first" : null} onClick={() => void create(s)} tip="Open the form with this geometry; you confirm the values and save">
          Create check…
        </Button>
      </div>
    </div>
  );
}

const ROLE_OK: Record<string, string[]> = {
  clearance: ["parts", "against"],
  interference: ["parts", "against"],
  pcb_mounting: ["board", "mounts"],
  move: ["moving", "obstacles", "exclude", "stop"],
  swing: ["moving", "base", "obstacles", "exclude"],
  tool_approach: ["screw", "obstacles", "exclude"],
  lift_off: ["moving", "base", "obstacles", "exclude"],
  slide: ["moving", "base", "obstacles", "exclude"],
};

async function create(s: Suggestion): Promise<void> {
  if (s.form === "fastener_joint") {
    const screw = s.parts.find((p) => p.role === "screw")?.solids[0];
    setRightTab("fasteners");
    startWizard();
    if (screw) await profileScrew(screw);
    toast("info", "Fastener joint: the stack along the screw was measured; confirm the roles, the screw specification and the requirements");
    return;
  }
  const form = s.form as FormId;
  const parts: Spec["parts"] = {};
  for (const p of s.parts) {
    if (!(ROLE_OK[form] ?? []).includes(p.role)) continue;
    parts[p.role] = p.solids.includes("*") ? "*" : p.solids.map((x) => ({ solid: x }) as PartRef);
  }
  if (form === "interference" && parts.parts === "*") {
    toast("warn", "An interference check needs the parts you care about: pick them in the form (the suggestion covers every solid)");
    parts.parts = [];
  }
  const faces: Spec["faces"] = {};
  const fr = (role: string) => s.faces.filter((f) => f.role === role).map((f) => ({ solid: f.solid, face_index: f.face_index }));
  if (form === "tool_approach") {
    faces.axis = fr("axis_cylinder")[0] ?? null;
    faces.target = fr("target_plane")[0] ?? null;
  } else if (form === "lift_off" || form === "slide") {
    const m = fr(form === "lift_off" ? "seat_moving" : "guide_moving");
    const b = fr(form === "lift_off" ? "seat_base" : "guide_base");
    faces.pairs = m.map((x, i) => ({ moving: x, base: b[i] ?? null }) as FacePair);
  } else if (form === "swing") {
    const mov = new Set((s.parts.find((p) => p.role === "moving")?.solids ?? []) as string[]);
    const all = fr("interface");
    const m = all.filter((x) => mov.has(x.solid));
    const b = all.filter((x) => !mov.has(x.solid));
    faces.interfaces = m.map((x, i) => ({ kind: "cylinder", moving: x, base: b[i] ?? null }) as FacePair);
  }
  const P = s.params ?? {};
  const values: Record<string, unknown> = {};
  if (form === "move" && Array.isArray(P.direction)) {
    values.direction = P.direction;
    if (typeof P.travel_mm === "number") {
      values.from_mm = 0;
      values.to_mm = P.travel_mm;
    }
  }
  if (form === "slide" && Array.isArray(P.direction)) values.direction = P.direction;
  if (form === "lift_off" && Array.isArray(P.normal)) values.normal = P.normal;
  if (form === "pcb_mounting") {
    for (const k of ["hole_diameter_range_mm", "expected_holes", "screw_diameter_mm"]) if (P[k] != null) values[k] = P[k];
  }
  if (form === "swing") {
    values.from_deg = 0;
  }
  const basis = `suggested from recognized geometry (${s.feature_ids.join(", ") || s.id}); geometry confirmed by the user`;
  startNew(form, { parts: { ...(defaultsFor(form)), ...parts }, faces, values, basis, origin: { suggestion: s.id, features: s.feature_ids } });
  toast("info", "Form opened from the suggestion: enter the floor and limits, check the geometry, then save");
}

function defaultsFor(form: FormId): Spec["parts"] {
  return ["clearance", "interference", "op_clearance"].includes(form) ? { against: "*" } : ["move", "swing", "tool_approach", "lift_off", "slide"].includes(form) ? { obstacles: "*" } : {};
}

export function _unused(): void {
  void reportError;
}
