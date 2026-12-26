/**
 * Requirement editor (phase12/SPEC.md 3): one form per checker construct. Every change is compiled and validated by the
 * server (the checker's own load_project and face resolvers); Save is refused while the checker refuses the project or
 * binds a picked face differently. Values are entered with units and stored in mm / deg.
 */
import { useEffect, useRef, useState } from "react";
import {
  CircleAlert,
  Crosshair,
  FlipHorizontal2,
  Info,
  MousePointer2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  Scan,
  Trash2,
  X,
} from "lucide-react";
import { fieldWords, FORMS, fmtVec, parseQuantity, type FieldKind, type PartRoleDef, type ValueFieldDef } from "../../authoring/forms";
import {
  answerSecond,
  answersTo,
  groupPlan,
  missingOf,
  openQuestion,
  solidsOfRef,
  freeName,
  choosePart,
  refName,
  beginPick,
  cancelEdit,
  decideHeld,
  heldBack,
  endPick,
  resolveStar,
  setFocusMode,
  setStarHighlight,
  frameEditor,
  previewValue,
  reloadForm,
  saveEdit,
  setPreviewT,
  strokeOf,
  neededGap,
  saveAndRun,
  togglePlay,
  updateSpec,
  useAuthoring,
  type EditorState,
} from "../../authoring/store";
import { differences } from "../../authoring/belongs";
import { closest, POSITIONS, previewText } from "../../authoring/sample";
import type { AuthoringDoc, FacePair, FaceRef, PartRef, Spec } from "../../authoring/types";
import { CHECK_QUESTION } from "../lib/checks";
import { color } from "../../theme";
import { toast, useStore } from "../../store";
import { useModelNames } from "../lib/names";
import { useStacks } from "../../stacks/store";
import { JobButton } from "../controls/JobButton";
import { Button, IconButton, SegmentedControl, Spinner, cx } from "../controls/controls";

const NO_SOLIDS: { key: string; label: string; node_path?: string }[] = [];

export function EditorPanel() {
  const ed = useAuthoring((s) => s.editor);
  const doc = useAuthoring((s) => s.doc);
  if (ed && doc) return <Editor key={ed.on.form} ed={ed} doc={doc} />; // a field's half-typed number doesn't go on into another form
  return (
    <div className="mc-editor mc-editor--empty faint small">
      No check is open. Add one with + beside Checks.
    </div>
  );
}

function Editor({ ed, doc }: { ed: EditorState; doc: AuthoringDoc }) {
  const def = FORMS[ed.spec.form];
  const v = ed.preview?.validation;
  const blocking = (ed.preview?.problems ?? []).filter(
    (p) => p.code === "binding_mismatch" || p.code === "binding_unresolved" || p.code.startsWith("part_"),
  );
  const held = heldBack(ed, doc);
  const saveReason = doc.read_only
    ? "Read-only example: make a working copy to save changes"
    : held
    ? "This check was changed in another window: first say whose values count"
    : ed.busy
    ? "The checker is still validating the latest change"
    : ed.error
      ? ed.error.message
      : !ed.preview
        ? "Waiting for the checker's validation"
        : v && v.status !== "ok"
          ? `The checker refuses the project: ${v.message}`
          : blocking.length
            ? blocking[0].message
            : openQuestion(ed)
              ? "First say what becomes of the part that you chose"
              : !ed.dirty
                ? "No change to save"
                : null;
  const reason = useRef(saveReason);
  reason.current = saveReason;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== "s" || document.querySelector(".mc-dialog")) return;
      if (useStacks.getState().workspace === "stacks") return; // there the same keys save the stack
      e.preventDefault();
      if (reason.current) toast("warn", `Not saved: ${reason.current}`);
      else void saveEdit();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const roles = (keep: (k: string) => boolean) => def.roles.filter((r) => keep(r.key)).map((r) => <PartRoleField key={r.key} role={r} ed={ed} />);
  const side = ["exclude", "stop"]; // rarely needed
  const custom = ed.spec.form === "move" && strokeOf(ed.spec) === "custom";
  const values = def.values.filter((f) => !f.advanced && !(ed.spec.form === "move" && !custom && ["from_mm", "to_mm"].includes(f.key)));
  return (
    <div className="mc-editor">
      <div className="mc-editor__body">
        <h3>{CHECK_QUESTION[ed.spec.form] ?? def.title}</h3>
        <p className="muted">{def.title}. {def.summary}</p>
        <fieldset>
          <legend>Parts</legend>
          {roles((k) => !side.includes(k))}
          {def.faces === "pairs" && <PairList ed={ed} list="pairs" />}
          {def.faces === "interfaces" && <PairList ed={ed} list="interfaces" />}
          {def.faces === "tool" && <ToolFaces ed={ed} />}
        </fieldset>
        <fieldset>
          <legend>{def.motion ? "Way and room" : "Room"}</legend>
          {values.filter((f) => f.kind === "vector").map((f) => <ValueField key={f.key} f={f} ed={ed} />)}
          {ed.spec.form === "move" && <MoveModeHelper ed={ed} />}
          {values.filter((f) => f.kind !== "vector").map((f) => <ValueField key={f.key} f={f} ed={ed} />)}
        </fieldset>
        <GapPreviewBox ed={ed} />
        <label className="mc-field">
          <span className="mc-field__label" data-tip="A measurement, a datasheet, a habit of your printer. It is written into the project and the report">Why this value?</span>
          <textarea
            className="mc-input mc-textarea"
            rows={2}
            value={ed.spec.basis ?? ""}
            placeholder="For example: fingers have to get around it"
            aria-label="Why this value?"
            onChange={(e) => updateSpec((s) => void (s.basis = e.target.value || null))}
          />
        </label>
        <Feedback ed={ed} />
        <details className="mc-editor__advanced">
          <summary>More: name, step, exceptions, tolerance band</summary>
          <IdentitySection ed={ed} />
          {roles((k) => side.includes(k))}
          {def.values.filter((f) => f.advanced).map((f) => <ValueField key={f.key} f={f} ed={ed} />)}
          {ed.spec.form === "swing" && <SwingAxisFlip ed={ed} />}
          <FocusToggle />
          <ClaimsNote text={def.claims} />
          <TextChange ed={ed} />
        </details>
      </div>
      <div className="mc-editor__foot">
        <div className="mc-editor__state small" role="status">{held ? <HeldBack ed={ed} file={held.now?.spec ?? null} gone={held.gone} /> : <CheckerStatus ed={ed} />}</div>
        {held && (
          <div className="row" data-testid="whose-values">
            <Button size="sm" onClick={() => decideHeld("theirs")} tip="What you typed here is given up">{held.gone ? "Close the form" : "Show the saved values"}</Button>
            <Button size="sm" onClick={() => decideHeld("mine")} tip={held.gone ? "Save adds it to the project again" : "Save writes them over the other window's values"}>{held.gone ? "Keep it as a new check" : "Keep what I typed"}</Button>
          </div>
        )}
        {!held && ed.error?.code === "conflict" && (
          <div className="row">
            <Button size="sm" icon={RefreshCw} onClick={() => void reloadForm()} tip="Read the project again. What you typed is kept; if the other window changed this very check, the form asks whose values count">Reload the project</Button>
          </div>
        )}
        <div className="row">
          <Button variant="primary" icon={Save} busy={ed.saving} disabledReason={saveReason} onClick={() => void saveEdit()} tip="Write this check into the project" kbd="Mod+S">Save</Button>
          <JobButton icon={Play} disabledReason={saveReason} onClick={() => void saveAndRun()} tip="Save this check and run all checks of the project">Save and run</JobButton>
          <span className="spacer" />
          <Button variant="ghost" onClick={cancelEdit} tip="Leave without saving">Cancel</Button>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ header pieces

/** The check in the file is not the one that this form was opened on, and something was typed here: both are told, and nothing is saved until the user has chosen. */
function HeldBack({ ed, file, gone }: { ed: EditorState; file: Spec | null; gone: boolean }) {
  if (gone) return <span className="mc-text-warn">This check was removed or renamed in another window. What you typed is in this form only.</span>;
  const other = file ? differences(ed.spec, file, FORMS[ed.spec.form].values.map((f) => ({ ...f, unit: { length: "mm", angle: "°" }[f.kind as string] }))) : [];
  return <span className="mc-text-warn">This check was changed in another window. {other.length ? `The file has: ${other.slice(0, 4).join("; ")}${other.length > 4 ? "; and more" : ""}.` : "It is the same as this form now."} Nothing was overwritten.</span>;
}

/** Is the form complete? The checker's own loader decides, on every change; it gives no verdict. */
function CheckerStatus({ ed }: { ed: EditorState }) {
  if (ed.busy) return <span className="row muted"><Spinner size={12} /> Looking at the form</span>;
  if (ed.error) return <span className="mc-text-fail">Not complete yet: {fieldWords(ed.error.message)}</span>;
  const v = ed.preview?.validation;
  if (!v) return null;
  return v.status === "ok" ? <span className="muted">{ed.dirty ? "Form complete, not saved." : "Saved."}</span> : <span className="mc-text-fail">Not complete yet</span>;
}

function IdentitySection({ ed }: { ed: EditorState }) {
  const doc = useAuthoring((s) => s.doc)!;
  const def = FORMS[ed.spec.form];
  const states = doc.states.map((s) => s.id);
  const procs = doc.procedures.map((p) => p.id);
  return (
    <div className="mc-editor__grid">
      <label className="mc-field">
        <span className="mc-field__label">Name</span>
        <input
          className="mc-input mono"
          value={ed.spec.id}
          spellCheck={false}
          aria-label="Name of the check"
          onChange={(e) => updateSpec((s) => void (s.id = e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, "_")))}
        />
      </label>
      {def.container === "operation" && (
        <>
          <label className="mc-field">
            <span className="mc-field__label" data-tip="The scene the operation is evaluated in: which parts are present, and their poses">
              Step
            </span>
            <select
              className="mc-input"
              value={ed.spec.state ?? ""}
              aria-label="Step"
              onChange={(e) => updateSpec((s) => void (s.state = e.target.value || null))}
            >
              {!states.includes("assembled") && <option value="">assembled: every part, as drawn</option>}
              {states.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
          <label className="mc-field">
            <span className="mc-field__label">Sequence</span>
            <select
              className="mc-input"
              value={ed.spec.procedure ?? ""}
              aria-label="Sequence"
              onChange={(e) => updateSpec((s) => void (s.procedure = e.target.value || null))}
            >
              {!procs.includes("checks") && <option value="">checks</option>}
              {procs.map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ parts

/** Something stands in this place already, and another part was chosen: what becomes of it is the user's to say. Until then everything stays as it was. */
function PartChoice({ ed, role }: { ed: EditorState; role: PartRoleDef }) {
  const [why, setWhy] = useState("");
  const name = useModelNames();
  const q = openQuestion(ed);
  if (!q || q.role !== role.key) return null;
  const plan = groupPlan(q, ed.replace), answers = answersTo(q, role), group = q.had !== "*" && "group" in q.had ? solidsOfRef(q.had).map(name) : null;
  return (
    <div className="mc-note mc-second" role="group" aria-label="Another part" data-testid="second-part">
      <p>
        {q.had === "*" ? "Every other part is checked here now." : `${refName(q.had)}${group?.length ? ` (${group.join(", ")})` : ""} is chosen already.`} You chose {refName(q.ref)}. Nothing has changed yet.
      </p>
      {answers.some((a) => a.how === "together") && (
        <input className="mc-input" aria-label="Why they move together" placeholder="Why do they move together? (optional)" value={why} onChange={(e) => setWhy(e.target.value)} />
      )}
      <div className="row">
        {answers.map((a, i) => (
          <Button key={a.how} size="sm" variant={i === 0 ? "primary" : a.how === "keep" ? "ghost" : undefined} onClick={() => void answerSecond(a.how, why.trim())}>{a.label}</Button>
        ))}
      </div>
      {!!plan?.keepsFor.length && answers[0].how === "together" && <small>The check {plan.keepsFor.join(", ")} uses this group, too, and keeps it as it is: a new group {plan.name} is made.</small>}
    </div>
  );
}

/** "Moves: tray, C12, module (3 parts)": by name, so that nobody has to work out what a group or "every other part" is. */
function namesOf(keys: string[], name: (k: string) => string, most = Infinity): string {
  const shown = keys.slice(0, most).map(name).join(", ");
  return `${shown}${keys.length > most ? ` and ${keys.length - most} more` : ""} (${keys.length} part${keys.length === 1 ? "" : "s"})`;
}
const NAMES_WORD: Record<string, string> = { moving: "Moves", base: "On", obstacles: "Against", against: "Against", parts: "Between" };
function RoleNames({ ed, role, list }: { ed: EditorState; role: PartRoleDef; list: PartRef[] }) {
  const name = useModelNames();
  const model = useStore((s) => s.model); // the names of the solids come with it
  const doc = useAuthoring((s) => s.doc);
  const keys = [...new Set(list.flatMap(solidsOfRef))], gone = list.flatMap(missingOf);
  if (gone.length) return <p className="mc-names mc-text-warn" data-testid={`names-${role.key}`}>{NAMES_WORD[role.key] ?? "These are"}: {keys.length ? `${namesOf(keys, name)}. ` : ""}Not found in the open model: {gone.join(", ")}</p>;
  // some obstacles only: how many of the others that is, as long as it is so
  if (keys.length && (role.key === "obstacles" || role.key === "against")) {
    const all = doc && model ? (resolveStar(ed, doc, model.info.solids, role.key)?.keys ?? []) : [];
    if (all.length > keys.length) return <p className="mc-names" data-testid={`names-${role.key}`}>Only against: {keys.map(name).join(", ")} ({keys.length} of {all.length} other parts)</p>;
  }
  if (!keys.length || !list.some((r) => "group" in r) && keys.length === list.length) return null; // the chips say it already
  return <p className="mc-names" data-testid={`names-${role.key}`}>{NAMES_WORD[role.key] ?? "These are"}: {namesOf(keys, name)}</p>;
}

function partLabel(r: PartRef, labels: Record<string, string>, solids: { key: string; label: string }[]): string {
  if ("alias" in r) return r.alias;
  if ("group" in r) return `group ${r.group}`;
  if ("solid" in r) return labels[r.solid] ?? solids.find((s) => s.key === r.solid)?.label ?? r.solid;
  return r.node;
}

function PartRoleField({ role, ed }: { role: PartRoleDef; ed: EditorState }) {
  const doc = useAuthoring((s) => s.doc)!;
  const labels = useAuthoring((s) => s.labels);
  const solids = useStore((s) => s.model?.info.solids) ?? NO_SOLIDS;
  const cur = ed.spec.parts[role.key];
  const star = cur === "*";
  const list = star || !cur ? [] : cur;
  const picking = ed.pick?.kind === "part" && ed.pick.role === role.key;
  // review12 D5: show what each alias selects (input and occurrence path), never just a name that two aliases share
  const options = [...doc.parts.map((p) => ({ v: `alias:${p.alias}`, l: `${p.alias}  —  ${p.input}: ${p.select.join(", ")}${p.many ? " (many)" : ""}` })), ...(role.groups ? doc.groups.map((g) => ({ v: `group:${g.name}`, l: `group ${g.name}` })) : [])];
  return (
    <div className="mc-field mc-field--row">
      <span className="mc-field__label" data-tip={role.help}>
        {role.label}
        {role.optional ? <span className="faint"> (optional)</span> : null}
      </span>
      <div className="mc-chips">
        {star && <span className="mc-chip">every other part</span>}
        {star && (ed.spec.parts.moving === undefined || (ed.spec.parts.moving !== "*" && (ed.spec.parts.moving?.length ?? 0) > 0)) && <StarResolution ed={ed} roleKey={role.key} />}
        {list.map((r, i) => (
          <span key={i} className="mc-chip mc-chip--part">
            {partLabel(r, labels, solids)}
            <button
              type="button"
              className="mc-chip__x"
              aria-label={`Remove ${partLabel(r, labels, solids)}`}
              onClick={() =>
                updateSpec((s) => {
                  const l = (s.parts[role.key] as PartRef[]).filter((_, j) => j !== i);
                  s.parts[role.key] = l.length || !role.star ? l : "*";
                })
              }
            >
              <X size={10} />
            </button>
          </span>
        ))}
        <button
          type="button"
          className={cx("mc-pickbtn", picking && "is-active")}
          onClick={() => (picking ? endPick() : beginPick({ kind: "part", role: role.key, multi: !role.one }, role.label))}
          data-tip="Pick in the 3D view"
        >
          <MousePointer2 size={11} /> {picking ? "Click it in the view" : "Pick"}
        </button>
        {solids.length > 0 && (
          <select
            className="mc-input mc-input--mini"
            value=""
            aria-label={`Choose ${role.label} from the model's parts`}
            onChange={(e) => {
              if (e.target.value) choosePart(role.key, { solid: e.target.value });
            }}
          >
            <option value="">From the list</option>
            {solids.map((o) => (
              <option key={o.key} value={o.key}>
                {/* lane H recheck D5: the occurrence path tells repeated parts apart */}
                {o.node_path && o.node_path !== o.label ? `${o.label}  —  ${o.node_path}` : o.label}
              </option>
            ))}
          </select>
        )}
        {options.length > 0 && (
          <select
            className="mc-input mc-input--mini"
            value=""
            aria-label={`Choose ${role.label} from the project's parts`}
            onChange={(e) => {
              const [k, n] = e.target.value.split(":");
              if (!n) return;
              choosePart(role.key, k === "group" ? { group: n } : { alias: n });
            }}
          >
            <option value="">Named in the project</option>
            {options.map((o) => (
              <option key={o.v} value={o.v}>
                {o.l}
              </option>
            ))}
          </select>
        )}
        {role.star && !star && (
          <button type="button" className="mc-link-btn small" onClick={() => updateSpec((s) => void (s.parts[role.key] = "*"))}>
            Every other part
          </button>
        )}
      </div>
      <RoleNames ed={ed} role={role} list={list} />
      <PartChoice ed={ed} role={role} />
    </div>
  );
}

/** phase 13 (A3): ghost the solids the edited check does not involve. */
function FocusToggle() {
  const focus = useAuthoring((s) => s.focus);
  return (
    <label className="mc-checkline">
      <input type="checkbox" checked={focus} onChange={(e) => setFocusMode(e.target.checked)} />
      <span>Fade the parts that this check does not involve</span>
    </label>
  );
}

/**
 * phase 13 (A4): what "every other part" means for this check, resolved for display from the loaded model: every solid
 * present in the check's state, less the moving parts and the exclusions. The checker resolves it itself when it runs.
 */
function StarResolution({ ed, roleKey }: { ed: EditorState; roleKey: string }) {
  const doc = useAuthoring((s) => s.doc)!;
  const solids = useStore((s) => s.model?.info.solids) ?? NO_SOLIDS;
  const name = useModelNames();
  const r = resolveStar(ed, doc, solids, roleKey);
  if (!r) return null;
  return (
    <span
      className="mc-star-res faint small"
      data-tip={`Resolved for display from the loaded model (the checker resolves the state itself):\n${r.note}\n\n${r.keys
        .slice(0, 40)
        .map(name)
        .join("\n")}${r.keys.length > 40 ? `\n… and ${r.keys.length - 40} more` : ""}`}
      onMouseEnter={() => setStarHighlight(r.keys)}
      onMouseLeave={() => setStarHighlight(null)}
    >
      {r.keys.length} part{r.keys.length === 1 ? "" : "s"}
    </span>
  );
}

// ------------------------------------------------------------------------------------------------ faces

function faceText(f: FaceRef | null | undefined, labels: Record<string, string>): string {
  if (!f) return "not picked";
  if ("face_index" in f) return `${labels[f.solid] ?? f.solid} · face ${f.face_index}`;
  if ("point_mm" in f) return `near ${fmtVec(f.point_mm)}`;
  return "datum (as written)";
}

function PairList({ ed, list }: { ed: EditorState; list: "pairs" | "interfaces" }) {
  const labels = useAuthoring((s) => s.labels);
  const rows = (ed.spec.faces[list] ?? []) as FacePair[];
  const noun = list === "pairs" ? (ed.spec.form === "slide" ? "guide pair" : "seat pair") : "interface";
  return (
    <div className="mc-pairs">
      <div className="mc-field__label" data-tip={
        list === "pairs"
          ? "Each pair is a face of the moving part resting on (or sliding over) a face of the base. Contact is allowed only on declared pairs; any other contact is a FAIL."
          : "Hinge interfaces: the bore and pin (cylinder) or thrust faces (plane) the part turns on. Contact is allowed only on these faces."
      }>
        {list === "pairs" ? (ed.spec.form === "slide" ? "Guide pairs" : "Seat pairs") : "Hinge interfaces"}
      </div>
      {rows.map((r, i) => (
        <div key={i} className="mc-pair">
          <div className="row">
            <input
              className="mc-input mc-input--mini mono"
              value={r.name ?? ""}
              placeholder={`${list === "pairs" ? "pair" : "interface"}_${i + 1}`}
              aria-label="Pair name"
              onChange={(e) => updateSpec((s) => void (((s.faces[list] as FacePair[])[i].name = e.target.value || undefined)))}
            />
            {list === "interfaces" && (
              <select
                className="mc-input mc-input--mini"
                value={r.kind ?? "cylinder"}
                aria-label="Interface kind"
                onChange={(e) => updateSpec((s) => void (((s.faces[list] as FacePair[])[i].kind = e.target.value as "cylinder" | "plane")))}
              >
                <option value="cylinder">cylinder (bore on pin)</option>
                <option value="plane">plane (thrust face)</option>
              </select>
            )}
            <span className="spacer" />
            <IconButton icon={Trash2} size="sm" label={`Remove ${noun} ${i + 1}`} onClick={() => updateSpec((s) => void (s.faces[list] = (s.faces[list] as FacePair[]).filter((_, j) => j !== i)))} />
          </div>
          {(["moving", "base"] as const).map((side) => {
            const picking = ed.pick?.kind === "pair" && ed.pick.list === list && ed.pick.index === i && ed.pick.side === side;
            return (
              <div key={side} className="mc-pair__side">
                <span className="faint small mc-pair__lbl">{side}</span>
                <span className={cx("small mono ellipsis", !r[side] && "faint")}>{faceText(r[side], labels)}</span>
                <button
                  type="button"
                  className={cx("mc-pickbtn", picking && "is-active")}
                  onClick={() => (picking ? endPick() : beginPick({ kind: "pair", list, index: i, side }, `${side} face of ${noun} ${i + 1}`))}
                >
                  <Crosshair size={11} /> {picking ? "Click it in the view" : "Pick"}
                </button>
              </div>
            );
          })}
        </div>
      ))}
      <Button
        size="sm"
        variant="ghost"
        icon={Plus}
        onClick={() => {
          updateSpec((s) => void (s.faces[list] = [...((s.faces[list] ?? []) as FacePair[]), { moving: null, base: null, ...(list === "interfaces" ? { kind: "cylinder" as const } : {}) }]));
          const idx = rows.length;
          beginPick({ kind: "pair", list, index: idx, side: "moving" }, `moving face of ${noun} ${idx + 1}`);
        }}
      >
        Add {noun}
      </Button>
    </div>
  );
}

function ToolFaces({ ed }: { ed: EditorState }) {
  const labels = useAuthoring((s) => s.labels);
  return (
    <div className="mc-pairs">
      {(["axis", "target"] as const).map((w) => {
        const picking = ed.pick?.kind === "toolface" && ed.pick.which === w;
        return (
          <div key={w} className="mc-pair__side">
            <span className="faint small mc-pair__lbl" data-tip={w === "axis" ? "A cylindrical face of the screw (shank or head side): its exact axis is the approach axis" : "The screw head's top face: the tool tip positions are measured from it"}>
              {w === "axis" ? "axis face" : "head face"}
            </span>
            <span className={cx("small mono ellipsis", !ed.spec.faces[w] && "faint")}>{faceText(ed.spec.faces[w], labels)}</span>
            <button type="button" className={cx("mc-pickbtn", picking && "is-active")} onClick={() => (picking ? endPick() : beginPick({ kind: "toolface", which: w }, w === "axis" ? "a cylindrical face of the screw" : "the screw head's top face"))}>
              <Crosshair size={11} /> {picking ? "Click it in the view" : "Pick"}
            </button>
          </div>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ values

function QuantityInput({ value, kind, onChange, ariaLabel, placeholder }: { value: unknown; kind: FieldKind; onChange: (v: unknown) => void; ariaLabel: string; placeholder?: string }) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? (value === null || value === undefined ? "" : String(value));
  const parsed = shown.trim() ? parseQuantity(shown, kind) : null;
  const unit = kind === "angle" ? "deg" : kind === "length" ? "mm" : "";
  const conv = parsed && "value" in parsed && parsed.unit && parsed.unit !== unit ? `= ${+parsed.value.toFixed(9)} ${unit}` : null;
  return (
    <span className="mc-qty">
      <input
        className={cx("mc-input mono mc-qty__in", parsed && "error" in parsed && "is-invalid")}
        value={shown}
        placeholder={placeholder ?? (unit ? `value ${unit}` : "value")}
        aria-label={ariaLabel}
        spellCheck={false}
        // Phase 18: every keystroke is the user's edit (it is "unsaved" at once and can be saved without leaving the field)
        onChange={(e) => {
          setDraft(e.target.value);
          const t = e.target.value.trim();
          if (!t) return onChange(null);
          const p = parseQuantity(t, kind);
          // plain numbers are stored as numbers; values with units are sent as written for the server to convert
          onChange("value" in p && (!p.unit || p.unit === unit) ? p.value : t);
        }}
        onBlur={() => setDraft(null)}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      />
      {unit && <span className="mc-qty__unit faint small">{unit}</span>}
      {conv && <span className="mc-qty__conv faint small">{conv}</span>}
      {parsed && "error" in parsed && <span className="mc-qty__err small">{parsed.error}</span>}
    </span>
  );
}

const AXES: [string, [number, number, number]][] = [
  ["+X", [1, 0, 0]],
  ["−X", [-1, 0, 0]],
  ["+Y", [0, 1, 0]],
  ["−Y", [0, -1, 0]],
  ["+Z", [0, 0, 1]],
  ["−Z", [0, 0, -1]],
];

function VectorField({ f, ed }: { f: ValueFieldDef; ed: EditorState }) {
  const v = ed.spec.values[f.key] as number[] | undefined;
  const picking = ed.pick?.kind === "direction" && ed.pick.key === f.key;
  return (
    <div className="mc-vec">
      <div className="row mc-vec__val">
        {!v ? <span className="small faint">not set</span> : !AXES.some(([, d]) => d.every((x, i) => x === v[i])) && <span className="mono small">{fmtVec(v)}</span>}
        {v && (
          <button type="button" className="mc-link-btn small" onClick={() => updateSpec((s) => void (s.values[f.key] = (s.values[f.key] as number[]).map((x) => (x === 0 ? 0 : -x))))}>
            <FlipHorizontal2 size={13} /> Turn round
          </button>
        )}
      </div>
      <div className="row mc-vec__btns">
        {AXES.map(([l, d]) => (
          <button key={l} type="button" className={cx("mc-axisbtn", v && d.every((x, i) => x === v[i]) && "is-active")} onClick={() => updateSpec((s) => void (s.values[f.key] = d))}>
            {l}
          </button>
        ))}
        <button type="button" className={cx("mc-pickbtn", picking && "is-active")} onClick={() => (picking ? endPick() : beginPick({ kind: "direction", key: f.key, from: "face" }, `${f.label}: a face normal or a cylinder axis`))} data-tip="Take the direction from a planar face's outward normal or a cylinder's axis">
          <Crosshair size={13} /> From a face
        </button>
      </div>
    </div>
  );
}

function ValueField({ f, ed }: { f: ValueFieldDef; ed: EditorState }) {
  const val = ed.spec.values[f.key];
  const key = f.key === "band_mm" ? "band_mm" : f.key;
  return (
    <div className="mc-field mc-field--row">
      <span className="mc-field__label" data-tip={f.help}>
        {f.label}
        {f.optional ? <span className="faint"> (optional)</span> : null}
      </span>
      {f.fixed !== undefined ? (
        <span className="mono small">{String(f.fixed)} {f.kind === "length" ? "mm" : ""} <span className="faint">(fixed)</span></span>
      ) : f.kind === "vector" ? (
        <VectorField f={f} ed={ed} />
      ) : f.kind === "range" ? (
        <span className="row">
          {[0, 1].map((i) => (
            <QuantityInput
              key={i}
              kind="length"
              ariaLabel={`${f.label} ${i ? "max" : "min"}`}
              placeholder={i ? "max mm" : "min mm"}
              value={Array.isArray(val) ? val[i] : null}
              onChange={(x) =>
                updateSpec((s) => {
                  const cur = Array.isArray(s.values[f.key]) ? [...(s.values[f.key] as unknown[])] : [null, null];
                  cur[i] = x;
                  s.values[f.key] = cur;
                })
              }
            />
          ))}
        </span>
      ) : (
        <QuantityInput
          kind={f.kind}
          ariaLabel={f.label}
          placeholder={f.placeholder}
          value={key === "band_mm" ? ed.spec.band_mm : val}
          onChange={(x) =>
            updateSpec((s) => {
              if (key === "band_mm") s.band_mm = x as number | string | null;
              else s.values[f.key] = x;
            })
          }
        />
      )}
    </div>
  );
}

/** How a part goes: out of the place where it is drawn, or into it; and how far. Both are one movement for the checker, which looks at the same
 * positions either way. */
function MoveModeHelper({ ed }: { ed: EditorState }) {
  const st = strokeOf(ed.spec);
  const [mode, setMode] = useState<"removal" | "insertion">(st === "insertion" ? "insertion" : "removal");
  const f = Number(ed.spec.values.from_mm), t = Number(ed.spec.values.to_mm);
  const travel = st === "insertion" ? -f : st === "removal" ? t : null;
  const apply = (m: "removal" | "insertion", v: number | null) =>
    updateSpec((s) => {
      // the name that the form gave follows the choice; a name that the user gave stays
      const other = m === "insertion" ? /^removal(_\d+)?$/ : /^insertion(_\d+)?$/;
      if (ed.replace === null && other.test(s.id)) s.id = freeName(m, (useAuthoring.getState().doc?.checks ?? []).map((c) => c.id));
      s.values.from_mm = v === null ? null : m === "insertion" ? -v : 0;
      s.values.to_mm = v === null ? null : m === "insertion" ? 0 : v;
    });
  return (
    <>
      <div className="mc-field mc-field--row">
        <span className="mc-field__label" data-tip="Take out: starts where the part is drawn. Put in: ends there. The same positions are checked either way">It goes</span>
        <SegmentedControl
          ariaLabel="It goes"
          size="sm"
          value={st === "insertion" ? "insertion" : st === "removal" ? "removal" : mode}
          onChange={(m) => {
            setMode(m);
            apply(m, travel);
          }}
          options={[{ value: "removal", label: "Out" }, { value: "insertion", label: "In" }]}
        />
      </div>
      {st !== "custom" && (
        <div className="mc-field mc-field--row">
          <span className="mc-field__label" data-tip="How far it travels">Travel</span>
          <QuantityInput
            kind="length"
            ariaLabel="Travel"
            value={travel}
            onChange={(v) => {
              const q = v === null ? null : parseQuantity(String(v), "length");
              apply(mode, q && "value" in q && q.value > 0 ? q.value : null);
            }}
          />
        </div>
      )}
    </>
  );
}

function SwingAxisFlip({ ed }: { ed: EditorState }) {
  return (
    <div className="mc-field mc-field--row">
      <span className="mc-field__label" data-tip="The hinge axis is measured from the picked cylinder; flipping it reverses which way positive angles turn.">
        Axis sense
      </span>
      <label className="row small">
        <input type="checkbox" checked={!!ed.spec.values.axis_flip} onChange={(e) => updateSpec((s) => void (s.values.axis_flip = e.target.checked || undefined))} />
        reverse the measured axis direction
      </label>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ preview + feedback

/** What this very preview moved, and against what, as the checker's own loader resolved it: not what the form above says. */
function PreviewNames({ ed }: { ed: EditorState }) {
  const name = useModelNames();
  const doc = useAuthoring((s) => s.doc), solids = useStore((s) => s.model?.info.solids) ?? NO_SOLIDS;
  const roles = ed.preview?.roles;
  if (!roles || !doc) return null;
  const moves = roles.moving ?? [], fixed = roles.parts ?? [], star = ed.spec.parts.obstacles === "*" ? "obstacles" : ed.spec.parts.against === "*" ? "against" : null;
  const out = new Set([...moves, ...fixed, ...(roles.exclude ?? [])]);
  const against = (star ? (resolveStar(ed, doc, solids, star)?.keys ?? []) : [...(roles.obstacles ?? []), ...(roles.against ?? [])]).filter((k) => !out.has(k));
  if (!moves.length && !fixed.length) return null;
  // the parts that this check will say nothing about: named under "exclude", or not among the named obstacles
  const seen = new Set([...against, ...moves, ...fixed, ...(roles.base ?? []), ...(roles.stop ?? []), ...(roles.screw ?? [])]);
  const rest = moves.length && !star ? (resolveStar(ed, doc, solids, "obstacles")?.keys ?? []) : (roles.exclude ?? []), left = [...new Set([...rest, ...(roles.exclude ?? [])])].filter((k) => !seen.has(k));
  return (
    <p className="mc-names" data-testid="preview-names">
      <b>{moves.length ? "Moves" : "Between"}:</b> {namesOf(moves.length ? moves : fixed, name)}
      {against.length > 0 && <><br /><span data-tip={against.map(name).join("\n")}><b>Against:</b> {namesOf(against, name, 8)}</span></>}
      {left.length > 0 && <><br /><span data-testid="preview-not" data-tip={left.map(name).join("\n")}><b>Not checked:</b> {namesOf(left, name, 8)}, left out in the check</span></>}
    </p>
  );
}

/** Before a run: where the parts go, and how close they come at the sampled positions. Measured now; no verdict. */
function GapPreviewBox({ ed }: { ed: EditorState }) {
  const gap = useAuthoring((s) => s.gap);
  const name = useModelNames();
  const pv = ed.preview?.preview;
  const need = neededGap(ed);
  const r = pv?.kind === "rotation" ? pv.rotation && [pv.rotation.from_deg, pv.rotation.to_deg] : pv?.translation && [pv.translation.from_mm, pv.translation.to_mm];
  const unit = pv?.kind === "rotation" ? "°" : " mm";
  const val = previewValue(ed);
  const asked = r ? POSITIONS : 1;
  const text = gap.status === "done" ? previewText(gap, asked, need, unit, name) : null;
  const c = closest(gap.points);
  return (
    <div className="mc-previewbox" data-testid="preview">
      <PreviewNames ed={ed} />
      <p className="mc-previewbox__what"><b>Preview.</b> {text ? text.title.replace(/^Preview: /, "").replace(/^./, (x) => x.toUpperCase()) : "No verdict."}</p>
      {r && (
        <div className="row">
          <IconButton icon={ed.playing ? Pause : Play} size="sm" label={ed.playing ? "Pause" : "Play the movement"} onClick={togglePlay} />
          <input
            type="range"
            className="mc-range"
            min={0}
            max={POSITIONS - 1}
            step={1}
            value={Math.round(ed.t * (POSITIONS - 1))}
            style={{ ["--pct" as string]: `${ed.t * 100}%` }}
            onChange={(e) => setPreviewT(Number(e.target.value) / (POSITIONS - 1))}
            aria-label="Position in the preview"
            aria-valuetext={val === null ? undefined : `${val.toFixed(2)}${unit}`}
          />
          <span className="num">{val === null ? "" : `${val.toFixed(2)}${unit}`}</span>
          <IconButton icon={Scan} size="sm" label="Fit the parts of this check" onClick={frameEditor} />
        </div>
      )}
      {gap.status === "running" && <p className="row muted"><Spinner size={12} /> Measuring {asked === 1 ? "as drawn" : `at ${asked} positions`}</p>}
      {gap.status === "off" && <p className="muted">{gap.why ?? "Complete the form to see the movement and the closest place."}</p>}
      {text && (
        <>
          {r && gap.points.length > 1 && <Dots points={gap.points.map((p) => [p.value, p.distance_mm])} need={need} at={val} from={r[0]} to={r[1]} />}
          {text.closest && (
            <p className={text.under ? "mc-text-fail" : undefined}>
              {text.closest}
              {text.under ? ". Less than you ask for." : ""}{" "}
              {c && r && Math.abs((val ?? NaN) - c.value) > 1e-6 && <button type="button" className="mc-link-btn" onClick={() => setPreviewT((c.value - r[0]) / (r[1] - r[0]))}>Go there</button>}
            </p>
          )}
        </>
      )}
    </div>
  );
}

/** The sampled gaps as points. They are not joined: nothing is known between them. */
function Dots({ points, need, at, from, to }: { points: [number, number][]; need: number | null; at: number | null; from: number; to: number }) {
  const W = 280, H = 54;
  const top = Math.max((need ?? 0) * 3, Math.min(...points.map((p) => p[1])) * 3, 0.5);
  const x = (v: number) => 5 + ((v - from) / (to - from || 1)) * (W - 10), y = (d: number) => H - 5 - (Math.min(d, top) / top) * (H - 12);
  return (
    <svg className="mc-dots" viewBox={`0 0 ${W} ${H}`} aria-hidden>
      {need !== null && <line x1={0} x2={W} y1={y(need)} y2={y(need)} stroke={color.textMuted} strokeDasharray="5 4" />}
      {points.map((p, i) => (p[1] > top ? <path key={i} d={`M${x(p[0]) - 3},9 l3,-5 l3,5 z`} fill={color.textFaint} /> : <circle key={i} cx={x(p[0])} cy={y(p[1])} r={at !== null && Math.abs(p[0] - at) < 1e-6 ? 4 : 2.6} fill={need !== null && need - p[1] >= 1e-6 ? color.fail : color.sampled} />))}
    </svg>
  );
}

function ClaimsNote({ text }: { text: string }) {
  return (
    <div className="mc-claims small">
      <Info size={12} aria-hidden /> <span>{text}</span>
    </div>
  );
}

function Feedback({ ed }: { ed: EditorState }) {
  const p = ed.preview;
  return (
    <div className="mc-feedback">
      {ed.error && (
        <div className="mc-error-box small">
          <CircleAlert size={12} aria-hidden /> {fieldWords(ed.error.message)}
        </div>
      )}
      {p && p.validation.status !== "ok" && (
        <div className="mc-error-box small">
          <strong>Checker:</strong> {fieldWords(p.validation.message)}
          {p.validation.next_step && <div className="faint">{p.validation.next_step}</div>}
        </div>
      )}
      {p?.problems.map((x, i) => (
        <div key={i} className="mc-error-box small">
          <strong>{x.code.replace(/_/g, " ")}:</strong> {fieldWords(x.message)}
        </div>
      ))}
      {p && p.notes.some((n) => !NAMING.test(n)) && (
        <ul className="mc-notes small faint">
          {p.notes.filter((n) => !NAMING.test(n)).map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}
      {p && p.anchors.length > 0 && (
        <div className="small faint" data-tip="Near points the editor computed inside the picked faces; the checker re-resolved each to the picked face">
          {p.anchors.length} face binding{p.anchors.length > 1 ? "s" : ""} computed and re-resolved by the checker
        </div>
      )}
    </div>
  );
}

/** Short names that the project file gets for its parts: bookkeeping, told with the text that is written. */
const NAMING = /^new part alias /;

/** What Save will write, for those who want to see it. */
function TextChange({ ed }: { ed: EditorState }) {
  const p = ed.preview;
  if (!p) return null;
  return (
    <details className="mc-toml">
      <summary>Change in the project file ({p.mode === "preserved" ? "comments and other blocks stay as they are" : "written anew"})</summary>
      <pre className="mono">{p.diff || "(no change)"}</pre>
    </details>
  );
}

export function specIsNew(spec: Spec): boolean {
  return !spec.container;
}
