/**
 * Fasteners (phase12/SPEC.md 5): fastener joints from the project's DFMA file, their verdicts from the open mcdfma
 * result (with worst cases, permissible variation and dominant contributors as the engine states them), the
 * cross-section, the joint wizard, screw specifications, the owned inventory, hardware comparison and manufacturing
 * advisories. Advisories are drawn on their own axis (I7); experimental families are labelled (I8).
 */
import { useEffect, useState } from "react";
import { Bolt, Crosshair, FlaskConical, Info, Play, Plus, Save, Trash2, X } from "lucide-react";
import {
  cancelWizard,
  deleteJoint,
  patchWizard,
  rebindJoint,
  profileScrew,
  refreshDfma,
  runDfma,
  saveScrew,
  saveSelection,
  uncertifiedLabel,
  saveWizard,
  selectJoint,
  startWizard,
  useDfma,
} from "../../authoring/dfma";
import { useAuthoring } from "../../authoring/store";
import type { DfmaCheck, DfmaJoint } from "../../authoring/types";
import { checkStale, setPickRequest, startJob, toast, useStore } from "../../store";
import { basename } from "../../format";
import { Button, EmptyState, IconButton, SectionLabel, cx } from "../controls/controls";
import { JobButton } from "../controls/JobButton";
import { FastenerSection } from "./FastenerSection";

const EVIDENCE = ["user_requirement", "manufacturer_spec", "standard", "measured_cad", "measured_physical", "process_calibration"];
const ADVISORY = ["unverified_assumption", "default_recommendation"];

/** A quarantined engine's word (P12-E4): neutral, never a verdict colour. */
function UncertifiedChip({ v, tip, compact }: { v: unknown; tip?: string; compact?: boolean }) {
  return (
    <span className="mc-chip mc-chip--uncertified" data-tip={`${uncertifiedLabel(v)}: ${tip ?? "the DFMA engine's own word"}. QUARANTINED: independent audit HOLD; not an engineering verdict, never a verified fix, purchasing recommendation or manufacturing approval.`}>
      {uncertifiedLabel(v, compact)}
    </span>
  );
}

function fmt(s: unknown): string {
  if (s === null || s === undefined || s === "") return "—";
  const v = Number(String(s).replace("~", ""));
  return Number.isFinite(v) ? (Math.abs(v) < 1e-9 ? "0.000" : v.toFixed(3)) : String(s);
}

export function FastenersPanel() {
  const pdoc = useAuthoring((s) => s.doc);
  const { doc, view, status, wizard, screwForm } = useDfma();
  useEffect(() => {
    void refreshDfma();
  }, [pdoc?.path, pdoc?.sha256]);
  const stale = useStore((s) => (view ? s.stale[view.path] : undefined));
  useEffect(() => {
    if (view) void checkStale(view.path);
  }, [view]);
  if (!pdoc)
    return (
      <EmptyState icon={Bolt} title="Fasteners" compact>
        Open or create a project first. Fastener joints live in the project's DFMA file (<span className="mono">NAME.dfma.toml</span>), which runs unchanged with <span className="mono">bin/mcdfma check</span>.
      </EmptyState>
    );
  return (
    <div className="mc-fasteners">
      <div className="mc-fasteners__head">
        <div className="row">
          <strong>Fasteners</strong>
          <span className="faint small">DFMA</span>
          <span className="spacer" />
          <JobButton size="sm" variant="subtle" icon={Play} disabledReason={!pdoc.dfma ? "Add a joint first" : null} onClick={() => void runDfma()} tip="Run bin/mcdfma check on the DFMA file: an uncertified diagnostic (quarantined engine)">
            Run diagnostics
          </JobButton>
        </div>
        {status && (
          <div className="small faint mc-fasteners__status" data-tip={`${status.engine}\n${status.audit}${status.audit_dir ? `\n${status.audit_dir}` : ""}`}>
            <FlaskConical size={11} aria-hidden /> {status.engine.split(" (")[0]} · {status.audit}
          </div>
        )}
        <div className="mono small faint ellipsis" data-tip={doc?.path}>
          {doc?.exists ? basename(doc.path) : "no DFMA file yet: it is created with the first screw or joint"}
        </div>
      </div>
      <div className="mc-fasteners__body">
        {(view?.quarantined || status?.quarantined || status?.default_experimental) && (
          <div className="mc-expbanner small" data-tip={status?.audit ?? ""}>
            <strong>QUARANTINED.</strong> An independent audit of the DFMA engine (2026-12-13) returned HOLD: obstructed
            screw passages, freely spinning captive nuts, missing requirements, wrong geometry selection and hardware
            optimization that bypasses geometric failures can all report PASS. Everything here is an uncertified
            diagnostic: it issues no engineering PASS, no verified fix, no purchasing recommendation and no
            manufacturing approval, and it is not part of the project's verification. Certified clearance and tool
            access come from MotionCheck checks.
          </div>
        )}
        {view && (
          <div className={cx("mc-resultline small", stale?.stale && "is-stale")} data-tip={stale?.reasons?.join("\n") || view.path}>
            {stale?.stale ? <strong>STALE</strong> : <span className="faint">result</span>} <span className="ellipsis">{basename(view.path)}</span>
            <UncertifiedChip compact v={view.engine_verdict} tip="Copied from the mcdfma result ($.verdict)" />
          </div>
        )}
        <Joints />
        {wizard ? <WizardBox /> : (
          <div className="row mc-fasteners__actions">
            <Button size="sm" icon={Plus} onClick={startWizard} disabledReason={!useStore.getState().model ? "Load the project's model first" : null}>
              New joint from a screw
            </Button>
            <Button size="sm" variant="ghost" icon={Plus} onClick={() => useDfma.setState({ screwForm: {} })}>
              Screw specification
            </Button>
          </div>
        )}
        {screwForm && <ScrewForm />}
        <Hardware />
        <Advisories />
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ joints

function Joints() {
  const { doc, view, activeJoint } = useDfma();
  const ids = [...new Set([...(view?.joints.map((j) => j.id) ?? []), ...Object.keys(doc?.joints ?? {})])];
  if (!ids.length) return <div className="mc-hint small faint">No fastener joint yet. Start from a modelled screw: the wizard lists the exact stack along its axis (mcdfma's own feature extraction) and proposes the head seat, clamped layers and female part for you to confirm.</div>;
  const active = view?.joints.find((j) => j.id === activeJoint) ?? null;
  return (
    <>
      <SectionLabel>Joints</SectionLabel>
      {ids.map((id) => {
        const j = view?.joints.find((x) => x.id === id);
        const lim = j?.limiting as Record<string, unknown> | undefined;
        return (
          <div key={id} className={cx("mc-check", activeJoint === id && "is-active")} onClick={() => selectJoint(id)} role="button" tabIndex={0}>
            <Bolt size={13} className="mc-check__icon" aria-hidden />
            <div className="mc-check__main">
              <div className="row">
                <span className="mono small">{id}</span>
                <span className="spacer" />
                {j ? (
                  <>
                    <UncertifiedChip compact v={j.engine_verdict} tip={`Copied from ${j.engine_verdict_path ?? j.json_path}`} />
                  </>
                ) : (
                  <span className="faint small">not run</span>
                )}
              </div>
              <div className="faint small ellipsis">
                {(j?.fastener ?? doc?.joints[id]?.fastener) as string}
                {lim?.check ? ` · limiting ${String(lim.check).split("/").pop()} ${fmt(lim.worst_margin_mm)} mm` : ""}
              </div>
            </div>
            <div className="mc-check__actions">
              <IconButton icon={Trash2} size="sm" label={`Delete joint ${id}`} onClick={() => void deleteJoint(id)} />
            </div>
          </div>
        );
      })}
      {active && <JointDetail j={active} />}
    </>
  );
}

function JointDetail({ j }: { j: DfmaJoint }) {
  const [open, setOpen] = useState<string | null>(null);
  const identity = (j.reasons ?? []).filter((r) => String(r).startsWith("cad_identity"));
  const unevaluated = j.unevaluated_requirements ?? [];
  return (
    <div className="mc-jointdetail">
      {unevaluated.length > 0 && (
        <div className="mc-stalebanner small" role="status">
          <strong>Requested, not evaluated.</strong>{" "}
          {unevaluated.map((u) => u.note).join("; ")}.
        </div>
      )}
      {identity.length > 0 && (
        <div className="mc-error-box small">
          <strong>INCONCLUSIVE: {identity.join(", ")}.</strong> A declared feature of this joint is not where it was (a revision moved
          it). mcdfma never re-matches it silently.
          <div className="row" style={{ marginTop: 4 }}>
            <Button size="sm" onClick={() => void rebindJoint(j.id)}>
              Re-bind on the loaded model…
            </Button>
          </div>
        </div>
      )}
      <FastenerSection j={j} />
      <table className="mc-table mc-table--dense small">
        <thead>
          <tr>
            <th>check</th>
            <th>verdict</th>
            <th className="num-col" data-tip="Margin at nominal values">nom.</th>
            <th className="num-col" data-tip="Worst case over the declared variation (exact; the engine's certified bound)">worst</th>
          </tr>
        </thead>
        <tbody>
          {j.checks.map((c) => (
            <CheckRow key={c.id} c={c} open={open === c.id} toggle={() => setOpen(open === c.id ? null : c.id)} />
          ))}
        </tbody>
      </table>
      {j.corrections.length > 0 && (
        <>
          <SectionLabel>Corrective suggestions</SectionLabel>
          {j.corrections.map((c, i) => (
            <div key={i} className="mc-correction small" data-tip={String(c.note ?? "")}>
              <span className="mono">{String(c.field)}</span> {Number(c.delta_mm) > 0 ? "+" : ""}
              {fmt(c.delta_mm)} mm — fixes {(c.fixes as string[] | undefined)?.map((x) => x.split("/").pop()).join(", ") || "—"}; joint after:{" "}
              <UncertifiedChip v={c.engine_verdict_after} tip="mcdfma's re-evaluation with the changed value: an uncertified engine suggestion, not a fix" />
              <span className="faint"> {String(c.basis ?? "")} · re-evaluated suggestion, not a verified fix</span>
            </div>
          ))}
        </>
      )}
      {j.advisories.length > 0 && (
        <>
          <SectionLabel>Advisories (empirical, not verdicts)</SectionLabel>
          {j.advisories.map((a, i) => (
            <div key={i} className="mc-advisory small">
              <span className="mc-chip mc-chip--advisory">advisory</span> {String(a.message ?? a.id)}
            </div>
          ))}
        </>
      )}
    </div>
  );
}

function CheckRow({ c, open, toggle }: { c: DfmaCheck; open: boolean; toggle: () => void }) {
  const spread = c.max_harmful_spread_mm as Record<string, string> | undefined;
  const contrib = (c.contributions as { variable: string; contribution_mm?: string; coefficient?: string; nominal_mm?: string; witness_mm?: string }[] | undefined) ?? [];
  return (
    <>
      <tr className="is-clickable" onClick={toggle} data-tip={c.json_path}>
        <td className="ellipsis">
          {c.label ?? c.family}
          {c.experimental && <span className="mc-chip mc-chip--experimental" data-tip={c.experimental_reason ?? "an open independent-audit finding concerns this check family"}>experimental</span>}
        </td>
        <td>
          <UncertifiedChip compact v={c.engine_verdict} tip={`Copied from ${c.json_path}.verdict${c.capability ? `; audit ${c.capability_audit}: ${c.capability}` : ""}`} />
        </td>
        <td className="num num-col">{fmt(c.nominal_margin_mm)}</td>
        <td className="num num-col">{fmt(c.worst_margin_mm)}</td>
      </tr>
      {open && (
        <tr>
          <td colSpan={4} className="mc-checkdetail">
            {c.requirement && (
              <div>
                requirement: <span className="mono">{c.requirement.relation} {fmt(c.requirement.limit_mm)} mm</span>{" "}
                <span className="faint">({String((c.requirement.source as { kind?: string } | undefined)?.kind ?? "")})</span>
              </div>
            )}
            {c.reasons.length > 0 && <div className="mc-text-warn">reasons: {c.reasons.join(", ")}</div>}
            {contrib.length > 0 && (
              <div>
                <div className="faint">dominant contributions at the worst case (engine):</div>
                {contrib.slice(0, 6).map((x, i) => (
                  <div key={i} className="mono">
                    {x.variable}: {x.contribution_mm ?? "—"} mm <span className="faint">(nominal {x.nominal_mm}, worst {x.witness_mm})</span>
                  </div>
                ))}
              </div>
            )}
            {spread && (
              <div>
                <div className="faint" data-tip="The largest harmful deviation of each dimension alone that keeps the requirement (mcdfma max_harmful_spread_mm)">permissible variation, one dimension at a time:</div>
                {Object.entries(spread).slice(0, 6).map(([k, v]) => (
                  <div key={k} className="mono">
                    {k}: {fmt(v)} mm
                  </div>
                ))}
              </div>
            )}
            {c.method != null && <div className="faint">method: {String(c.method)}</div>}
          </td>
        </tr>
      )}
    </>
  );
}

// ------------------------------------------------------------------------------------------------ wizard

function WizardBox() {
  const w = useDfma((s) => s.wizard)!;
  const doc = useDfma((s) => s.doc);
  const solids = useStore((s) => s.model?.info.solids) ?? [];
  const screws = Object.keys(doc?.screws ?? {});
  const p = w.proposal;
  const reason = !w.profile
    ? "Choose the modelled screw"
    : !p?.seat || !p?.female
      ? "The proposal is incomplete (see the ambiguities)"
      : !w.fastener
        ? "Add a screw specification first"
        : !w.reqSource.kind || !w.reqSource.ref.trim()
          ? "State the source of the requirements"
          : !Object.values(w.requirements).some((v) => v.trim())
            ? "State at least one requirement"
            : null;
  return (
    <div className="mc-wizard">
      <div className="row">
        <strong className="small">New fastener joint</strong>
        <span className="spacer" />
        <IconButton icon={X} size="sm" label="Cancel" onClick={cancelWizard} />
      </div>
      <div className="mc-field mc-field--row">
        <span className="mc-field__label">Screw (modelled)</span>
        <span className="row">
          <select className="mc-input mc-input--mini" value={w.screwSolid ?? ""} aria-label="Modelled screw" onChange={(e) => e.target.value && void profileScrew(e.target.value)}>
            <option value="">choose…</option>
            {solids.map((s) => (
              <option key={s.key} value={s.key}>
                {s.label}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="mc-pickbtn"
            onClick={() =>
              setPickRequest({
                label: "Click the modelled screw",
                wantFace: false,
                onPick: (e) => {
                  setPickRequest(null);
                  if (e.solid) void profileScrew(e.solid);
                },
              })
            }
          >
            <Crosshair size={11} /> pick
          </button>
        </span>
      </div>
      {w.busy && <div className="small faint">measuring the stack along the axis (mcdfma.cad.axial)…</div>}
      {w.error && <div className="mc-error-box small">{w.error}</div>}
      {w.profile && p && (
        <>
          <div className="mc-claims small">
            <Info size={12} aria-hidden /> <span>{p.label}. Axis from mcdfma's screw_axis; positions s from the head top along the axis.</span>
          </div>
          <table className="mc-table mc-table--dense small">
            <thead>
              <tr>
                <th>role</th>
                <th>part</th>
                <th className="num-col">s / range mm</th>
                <th className="num-col">Ø</th>
              </tr>
            </thead>
            <tbody>
              {p.seat && (
                <tr>
                  <td>head seat</td>
                  <td>{p.seat.selector}</td>
                  <td className="num num-col">{fmt(p.seat.s)}</td>
                  <td />
                </tr>
              )}
              {p.layers.map((L, i) => (
                <tr key={i}>
                  <td>layer {i + 1}</td>
                  <td>{L.part}</td>
                  <td className="num num-col">
                    {fmt(L.hole.s0)}–{fmt(L.hole.s1)}
                  </td>
                  <td className="num num-col">{fmt((L.hole.r ?? 0) * 2)}</td>
                </tr>
              ))}
              {p.female && (
                <tr>
                  <td>female ({p.female.kind.replace(/_/g, " ")})</td>
                  <td>{p.female.part}</td>
                  <td className="num num-col">
                    {fmt(p.female.pilot.s0)}–{fmt(p.female.bottom?.s ?? p.female.pilot.s1)}
                  </td>
                  <td className="num num-col">{fmt((p.female.pilot.r ?? 0) * 2)}</td>
                </tr>
              )}
              <tr className="faint">
                <td>screw</td>
                <td>{w.profile.screw.selector}</td>
                <td className="num num-col">
                  {fmt(w.profile.screw.s_head_top)}–{fmt(w.profile.screw.s_tip)}
                </td>
                <td className="num num-col">{fmt(w.profile.screw.shank_radius_mm * 2)}</td>
              </tr>
            </tbody>
          </table>
          {p.ambiguities.map((a, i) => (
            <div key={i} className="mc-error-box small">
              {a}
            </div>
          ))}
          <div className="mc-field mc-field--row">
            <span className="mc-field__label">Joint id</span>
            <input className="mc-input mc-input--mini mono" value={w.id} aria-label="Joint id" onChange={(e) => patchWizard({ id: e.target.value.replace(/[^A-Za-z0-9_]/g, "_") })} />
          </div>
          <div className="mc-field mc-field--row">
            <span className="mc-field__label" data-tip="The purchased screw (its specification with tolerances and sources). The modelled screw only gives the axis.">
              Fastener spec
            </span>
            <select className="mc-input mc-input--mini" value={w.fastener} aria-label="Fastener specification" onChange={(e) => patchWizard({ fastener: e.target.value })}>
              <option value="">{screws.length ? "choose…" : "none: add a screw specification"}</option>
              {screws.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </div>
          {[
            ["min_bottom_clearance_mm", "Min bottom clearance", "space left beyond the tip (no bottoming before the head seats)"],
            ["min_overlap_mm", "Min overlap", "screw length inside the female region (any thread form)"],
            ["min_engagement_mm", "Min engagement", "full-form thread overlap (needs point and thread-start data)"],
            ["min_head_recess_mm", "Min head recess", "head top below the surface (0 = flush allowed)"],
          ].map(([k, l, tip]) => (
            <div key={k} className="mc-field mc-field--row">
              <span className="mc-field__label" data-tip={tip}>
                {l} <span className="faint">(mm)</span>
              </span>
              <input className="mc-input mc-input--mini mono" value={w.requirements[k] ?? ""} placeholder="—" aria-label={l} onChange={(e) => patchWizard({ requirements: { ...w.requirements, [k]: e.target.value } })} />
            </div>
          ))}
          <SourcePicker value={w.reqSource} onChange={(v) => patchWizard({ reqSource: v })} what="requirements" />
          <div className="row">
            <Button size="sm" variant="primary" icon={Save} busy={w.busy} disabledReason={reason} onClick={() => void saveWizard()}>
              Save joint
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

function SourcePicker({ value, onChange, what }: { value: { kind: string; ref: string }; onChange: (v: { kind: string; ref: string }) => void; what: string }) {
  return (
    <div className="mc-field mc-field--row">
      <span className="mc-field__label" data-tip="Every value carries its provenance. Evidence-grade kinds can decide a verdict; unverified assumptions and default recommendations are advisory only (dependent checks become INCONCLUSIVE).">
        Source of {what}
      </span>
      <span className="col gap6">
        <select className="mc-input mc-input--mini" value={value.kind} aria-label={`Source kind of ${what}`} onChange={(e) => onChange({ ...value, kind: e.target.value })}>
          <option value="">choose…</option>
          <optgroup label="evidence">
            {EVIDENCE.map((k) => (
              <option key={k} value={k}>
                {k.replace(/_/g, " ")}
              </option>
            ))}
          </optgroup>
          <optgroup label="advisory only">
            {ADVISORY.map((k) => (
              <option key={k} value={k}>
                {k.replace(/_/g, " ")}
              </option>
            ))}
          </optgroup>
        </select>
        <input className="mc-input mc-input--mini" value={value.ref} placeholder="reference: drawing, datasheet, declared value…" aria-label={`Source reference of ${what}`} onChange={(e) => onChange({ ...value, ref: e.target.value })} />
      </span>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ screw form

function ScrewForm() {
  const [f, setF] = useState<Record<string, string>>({
    id: "",
    size: "",
    thread_type: "thread_forming_plastic",
    head: "pan",
    length_convention: "under_head",
    length: "",
    length_tol: "",
    major: "",
    major_min: "",
    head_d_min: "",
    head_d: "",
    head_h_min: "",
    head_h: "",
    bearing_d_min: "",
    bearing_d: "",
    unthreaded: "",
    point: "",
    dk_min: "",
    dk: "",
    angle: "90",
    angle_plus: "2",
  });
  const [src, setSrc] = useState({ kind: "", ref: "" });
  const setK = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target.value });
  const num = (s: string) => (s.trim() === "" ? null : Number(s));
  const dim = (nom: string, plus?: string, minus?: string, lo?: string) => {
    const v = num(nom);
    if (v === null) return undefined;
    const out: Record<string, unknown> = { nominal_mm: v, source: src };
    if (lo !== undefined && num(lo) !== null) out.range_mm = [num(lo), v];
    else {
      if (plus !== undefined) out.plus_mm = num(plus) ?? 0;
      if (minus !== undefined) out.minus_mm = num(minus) ?? 0;
    }
    return out;
  };
  // lane H recheck (D9): a dimension's worst case depends on the check (a smaller countersunk head seats deeper; a
  // larger one protrudes), so a single "max" is never written as an exact value: give both bounds, or neither (unknown)
  const rng = (lo: string, hi: string) => {
    const a = num(lo);
    const b = num(hi);
    if (a === null || b === null) return undefined;
    return { nominal_mm: (a + b) / 2, range_mm: [a, b], source: src };
  };
  const PAIRS: [string, string, string][] = [
    ["head_d_min", "head_d", "Head Ø"],
    ["head_h_min", "head_h", "Head height"],
    ["bearing_d_min", "bearing_d", "Bearing Ø"],
    ...(f.head === "countersunk" ? ([["dk_min", "dk", "dk theoretical"]] as [string, string, string][]) : []),
  ];
  const half = PAIRS.find(([a, b]) => (f[a].trim() === "") !== (f[b].trim() === ""));
  const inverted = PAIRS.find(([a, b]) => num(f[a]) !== null && num(f[b]) !== null && num(f[a])! > num(f[b])!);
  const reason = !f.id.trim()
    ? "Name the screw"
    : half
      ? `${half[2]}: give both min and max, or leave both empty (unknown: the checks that need it stay INCONCLUSIVE)`
      : inverted
        ? `${inverted[2]}: min exceeds max`
    : !f.size || !f.length || !f.major
      ? "Size, length and major diameter are required"
      : f.head === "countersunk" && !f.angle
        ? "A countersunk head needs the head angle"
        : !src.kind || !src.ref.trim()
          ? "State the source"
          : null;
  return (
    <div className="mc-wizard">
      <div className="row">
        <strong className="small">Screw specification</strong>
        <span className="spacer" />
        <IconButton icon={X} size="sm" label="Close" onClick={() => useDfma.setState({ screwForm: null })} />
      </div>
      {[
        ["id", "Id", "e.g. M2p5x8_pan"],
        ["size", "Size", "M2.5"],
      ].map(([k, l, ph]) => (
        <div key={k} className="mc-field mc-field--row">
          <span className="mc-field__label">{l}</span>
          <input className="mc-input mc-input--mini mono" value={f[k]} placeholder={ph} aria-label={l} onChange={setK(k)} />
        </div>
      ))}
      <div className="mc-field mc-field--row">
        <span className="mc-field__label">Thread</span>
        <select className="mc-input mc-input--mini" value={f.thread_type} onChange={setK("thread_type")} aria-label="Thread type">
          {["thread_forming_plastic", "iso_metric_coarse", "iso_metric_fine", "user_declared"].map((x) => (
            <option key={x} value={x}>
              {x.replace(/_/g, " ")}
            </option>
          ))}
        </select>
      </div>
      <div className="mc-field mc-field--row">
        <span className="mc-field__label" data-tip="Where the stated length is measured from: under the head (pan, socket…) or overall (countersunk heads, ISO 7046)">Length is</span>
        <select className="mc-input mc-input--mini" value={f.length_convention} onChange={setK("length_convention")} aria-label="Length convention">
          <option value="under_head">under the head</option>
          <option value="overall">overall (countersunk)</option>
        </select>
      </div>
      <div className="mc-field mc-field--row">
        <span className="mc-field__label">Head</span>
        <select className="mc-input mc-input--mini" value={f.head} onChange={setK("head")} aria-label="Head">
          {["pan", "cheese", "socket", "button", "hex", "flange", "countersunk"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
      </div>
      {[
        ["length", "Length under head (mm)"],
        ["length_tol", "Length ± (mm)"],
        ["major", "Major Ø max (mm)"],
        ["major_min", "Major Ø min (mm)"],
        ["head_d_min", "Head Ø min (mm)"],
        ["head_d", "Head Ø max (mm)"],
        ["head_h_min", "Head height min (mm)"],
        ["head_h", "Head height max (mm)"],
        ["bearing_d_min", "Bearing Ø min (mm, optional)"],
        ["bearing_d", "Bearing Ø max (mm, optional)"],
        ["unthreaded", "Unthreaded under head max (mm, optional)"],
        ["point", "Incomplete point max (mm, optional)"],
        ...(f.head === "countersunk"
          ? [
              ["dk_min", "dk theoretical min (mm; empty = unknown)"],
              ["dk", "dk theoretical max (mm)"],
              ["angle", "Head angle (°)"],
              ["angle_plus", "Head angle + (°)"],
            ]
          : []),
      ].map(([k, l]) => (
        <div key={k} className="mc-field mc-field--row">
          <span className="mc-field__label">{l}</span>
          <input className="mc-input mc-input--mini mono" value={f[k]} aria-label={l} onChange={setK(k)} />
        </div>
      ))}
      <SourcePicker value={src} onChange={setSrc} what="these dimensions" />
      <Button
        size="sm"
        variant="primary"
        icon={Save}
        disabledReason={reason}
        onClick={() => {
          const spec: Record<string, unknown> = {
            id: f.id.trim(),
            size: f.size,
            thread_type: f.thread_type,
            head: f.head,
            length_convention: f.length_convention,
            length: dim(f.length, f.length_tol || "0", f.length_tol || "0"),
            major_diameter: dim(f.major, undefined, undefined, f.major_min || f.major),
            source: src,
          };
          const hd = rng(f.head_d_min, f.head_d);
          if (hd) spec.head_diameter = hd;
          const hh = rng(f.head_h_min, f.head_h);
          if (hh) spec.head_height = hh;
          const bd = rng(f.bearing_d_min, f.bearing_d);
          if (bd) spec.bearing_diameter = bd;
          // unthreaded length and incomplete point are maxima: range [0, max] (left out = the engine's INCONCLUSIVE)
          if (f.unthreaded) spec.underhead_unthreaded = dim(f.unthreaded, undefined, undefined, "0");
          if (f.point) spec.point_incomplete = dim(f.point, undefined, undefined, "0");
          if (f.head === "countersunk") {
            spec.dk_theoretical = rng(f.dk_min, f.dk) ?? "unknown";
            spec.head_angle = dim(f.angle, f.angle_plus || "0", "0");
          }
          void saveScrew(spec);
        }}
      >
        Save screw
      </Button>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ hardware

function Hardware() {
  const doc = useDfma((s) => s.doc);
  const view = useDfma((s) => s.view);
  const [owned, setOwned] = useState<string | null>(null);
  const [lengths, setLengths] = useState("");
  const screws = Object.entries(doc?.screws ?? {});
  if (!doc?.exists) return null;
  const sel = view?.selection as Record<string, unknown> | undefined;
  const status = useDfma.getState().status;
  const selectBlocked = status?.blocked_operations?.select ?? (status?.quarantined !== false ? "the DFMA engine is quarantined" : null);
  return (
    <>
      <SectionLabel>Hardware</SectionLabel>
      {screws.map(([id, s]) => (
        <div key={id} className="small mc-hwrow">
          <span className="mono">{id}</span>{" "}
          <span className="faint">
            {String(s.size)} {String(s.head)} · L {fmt((s.length as { nominal_mm?: number })?.nominal_mm)} · {String((s.source as { kind?: string })?.kind ?? "")}
          </span>
        </div>
      ))}
      <div className="mc-field mc-field--row">
        <span className="mc-field__label" data-tip="Screw ids you already own; the comparison prefers them (mcdfma selection inventory)">
          Owned inventory
        </span>
        <span className="col gap6">
          <input className="mc-input mc-input--mini mono" value={owned ?? doc.inventory.join(", ")} placeholder="e.g. M2.5x6, M2.5x8" aria-label="Owned inventory" onChange={(e) => setOwned(e.target.value)} />
        </span>
      </div>
      <div className="mc-field mc-field--row">
        <span className="mc-field__label" data-tip="Candidate lengths of each screw specification, compared by mcdfma select at every joint (fewest distinct parts first)">
          Compare lengths
        </span>
        <input className="mc-input mc-input--mini mono" value={lengths} placeholder="e.g. 5, 6, 8, 10" aria-label="Candidate lengths" onChange={(e) => setLengths(e.target.value)} />
      </div>
      <JobButton
        size="sm"
        disabledReason={
          selectBlocked
            ? `Quarantined: ${selectBlocked}`
            : !screws.length
              ? "Add a screw specification first"
              : !lengths.trim()
                ? "Enter candidate lengths"
                : null
        }
        onClick={() => {
          const ls = lengths.split(/[ ,;]+/).map(Number).filter((x) => x > 0);
          void saveSelection(
            {
              candidates: screws.map(([id]) => ({ template: id, lengths_mm: ls, id_format: `${id.split("x")[0]}x{L}` })),
              owned: (owned ?? doc.inventory.join(",")).split(/[ ,;]+/).filter(Boolean),
            },
            true,
          ).then(() => toast("info", "Hardware comparison started (mcdfma select)"));
        }}
      >
        Compare hardware
      </JobButton>
      {selectBlocked && (
        <div className="mc-hint small faint">
          Hardware comparison is quarantined (independent audit HOLD: selection can bypass geometric failures). No
          purchasing recommendation is made.
        </div>
      )}
      {sel && (
        <div className="small">
          <div className="mc-stalebanner small">
            <strong>Quarantined selection result.</strong> {String(sel.note ?? "")}
          </div>
          <div>
            engine: single specification possible: <strong>{String(sel.single_spec_possible)}</strong> (uncertified)
          </div>
          {((sel.checks as Record<string, unknown>[]) ?? [])
            .filter((c) => String(c.id).startsWith("location:"))
            .map((c) => (
              <div key={String(c.id)} className="mono small">
                {String(c.id).replace("location:", "")}: {((c.accepted as string[]) ?? []).join(", ") || "none accepted"}
              </div>
            ))}
        </div>
      )}
    </>
  );
}

function Advisories() {
  const view = useDfma((s) => s.view);
  const doc = useDfma((s) => s.doc);
  const pdoc = useAuthoring((s) => s.doc);
  // one entry per distinct advisory (the engine repeats a family-wide note for every joint)
  const adv = (view?.advisories ?? []).filter(
    (a, i, all) => all.findIndex((b) => JSON.stringify([b.id, b.message]) === JSON.stringify([a.id, a.message])) === i,
  );
  return (
    <>
      <SectionLabel
        right={
          <JobButton
            size="sm"
            variant="subtle"
            disabledReason={!doc?.fdm ? "The DFMA file has no [fdm] profile (nozzle, layer, minimum wall …): add one to screen printability" : null}
            onClick={() => pdoc?.dfma && void startJob({ kind: "dfma_fdm", project: pdoc.dfma })}
            tip="Run mcdfma fdm: printability screening on the advisory axis (never a verdict)"
          >
            FDM screen
          </JobButton>
        }
      >
        Manufacturing advisories
      </SectionLabel>
      {!adv.length && <div className="mc-hint small faint">No advisory in the open result.</div>}
      <div className="faint small mc-hint">Empirical guidance on a separate axis: never a verdict, never counted as certified.</div>
      {adv.map((a, i) => (
        <div key={i} className="mc-advisory small">
          <span className="mc-chip mc-chip--advisory">{String(a.severity ?? "advisory")}</span> {String(a.message ?? a.id)}
        </div>
      ))}
    </>
  );
}
