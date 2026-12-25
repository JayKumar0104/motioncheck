/**
 * The Stacks workspace (phase13/SPEC.md S7): a separate local calculation workflow for closed-box affine tolerance
 * stacks. Every number on this screen is the server's exact recomputation of the draft or of the saved file (J3). The
 * outcome is a calculation, drawn in a neutral style: no PASS/FAIL word and no verdict colour (J1), and nothing here
 * reaches the MotionCheck verdicts, Findings, Compare or the report (J2).
 */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Calculator,
  FileCheck2,
  FolderOpen,
  Plus,
  RotateCcw,
  Save,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { Button, EmptyState, IconButton, SegmentedControl, Spinner, cx } from "../controls/controls";
import { openFileDialog } from "../../store";
import { useAuthoring } from "../../authoring/store";
import { basename, dirname } from "../../format";
import {
  addConstant,
  addDimension,
  computeNow,
  deleteStack,
  moveTerm,
  openFolder,
  openStack,
  openStackFile,
  recordStack,
  removeTerm,
  revertStack,
  saveStack,
  select,
  setDimension,
  setEntryMode,
  setNewOpen,
  setTerm,
  setUnit,
  newStack,
  updateDraft,
  useStacks,
} from "../../stacks/store";
import {
  UNITS,
  deviations,
  describeTolerance,
  parseQty,
  showRational,
  signed,
  splitStored,
  symmetric,
  toStored,
  unitLabel,
  type LenUnit,
} from "../../stacks/decimal";
import type {
  DimResult,
  Num,
  StackCompute,
  StackDimensionModel,
  StackModel,
  StackOutcome,
  StackSource,
  StackTermModel,
} from "../../stacks/types";

const OUTCOME_LABEL: Record<StackOutcome, string> = {
  clears: "Clears the limit",
  violates: "Violates the limit",
  open_band: "Open · within ±δ",
  open_assumption: "Open · rests on an assumption",
};

const SOURCE_KINDS: { id: string; label: string; short: string }[] = [
  { id: "drawing", label: "Drawing / CAD", short: "DWG" },
  { id: "datasheet", label: "Datasheet / catalogue", short: "DS" },
  { id: "requirement", label: "Requirement / specification", short: "REQ" },
  { id: "process_allowance", label: "Process allowance", short: "PROC" },
  { id: "measurement", label: "Measurement (with uncertainty)", short: "MEAS" },
  { id: "assumption", label: "Assumption (unverified)", short: "ASSUME" },
];

// ------------------------------------------------------------------------------------------------ helpers

function useUnit(): LenUnit {
  return useStacks((s) => s.unit);
}

function Val({ n, unit, sign, unitSuffix = true }: { n: Num | null | undefined; unit: LenUnit; sign?: boolean; unitSuffix?: boolean }) {
  if (!n) return <span className="faint">—</span>;
  const r = showRational(n.exact, unit, unit === "in" ? 6 : unit === "um" ? 3 : 4);
  const t = sign ? signed(r.text) : r.text.replace(/^-/, "−");
  return (
    <span className="mono" data-tip={`exact: ${n.exact} mm${n.terminating ? ` = ${n.decimal} mm` : ""}`}>
      {r.exact ? "" : "≈"}
      {t}
      {unitSuffix && <span className="mc-unit"> {unitLabel(unit)}</span>}
    </span>
  );
}

function ratioText(n: Num | null | undefined): string {
  if (!n) return "—";
  const r = showRational(n.exact, "mm", 6);
  return (r.exact ? "" : "≈") + r.text.replace(/^-/, "−");
}

function pct(n: Num | null | undefined): string {
  if (!n) return "—";
  const v = Number(n.decimal) * 100;
  return `${v >= 9.95 ? v.toFixed(0) : v.toFixed(1)} %`;
}

/** Text field that keeps the designer's text while typing and writes an explicit-unit string. */
function QtyField({
  value,
  onCommit,
  unit,
  ariaLabel,
  width = 92,
  readOnly,
  invalid,
  placeholder,
}: {
  value: string | null | undefined;
  onCommit: (v: string) => void;
  unit: LenUnit;
  ariaLabel: string;
  width?: number;
  readOnly?: boolean;
  invalid?: boolean;
  placeholder?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? value ?? "";
  const commit = () => {
    if (draft === null) return;
    const v = draft.trim();
    onCommit(v === "" ? "" : toStored(v, unit));
    setDraft(null);
  };
  return (
    <input
      className={cx("mc-input mono mc-qty", invalid && "is-invalid", readOnly && "is-readonly")}
      style={{ width }}
      value={shown}
      readOnly={readOnly}
      aria-label={ariaLabel}
      placeholder={placeholder ?? `0 ${unitLabel(unit)}`}
      spellCheck={false}
      onFocus={(e) => requestAnimationFrame(() => e.target.select())}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          commit();
          (e.target as HTMLInputElement).blur();
        } else if (e.key === "Escape") {
          setDraft(null);
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

function TextField({
  value,
  onCommit,
  ariaLabel,
  placeholder,
  mono,
  className,
}: {
  value: string | null | undefined;
  onCommit: (v: string) => void;
  ariaLabel: string;
  placeholder?: string;
  mono?: boolean;
  className?: string;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const shown = draft ?? value ?? "";
  const commit = () => {
    if (draft === null) return;
    onCommit(draft);
    setDraft(null);
  };
  return (
    <input
      className={cx("mc-input", mono && "mono", className)}
      value={shown}
      aria-label={ariaLabel}
      placeholder={placeholder}
      spellCheck={false}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          commit();
          (e.target as HTMLInputElement).blur();
        }
      }}
    />
  );
}

function problemsAt(c: StackCompute | null, prefix: string): string[] {
  return (c?.problems ?? []).filter((p) => p.path === prefix || p.path.startsWith(prefix + ".")).map((p) => p.message);
}

// ------------------------------------------------------------------------------------------------ workspace

export function StacksWorkspace() {
  const folder = useStacks((s) => s.folder);
  const doc = useStacks((s) => s.doc);
  const projectPath = useAuthoring((s) => s.doc?.path ?? null);

  // default folder: the open project's folder
  useEffect(() => {
    if (!folder && projectPath) void openFolder(dirname(projectPath));
  }, [folder, projectPath]);

  // Cmd/Ctrl-S saves the draft while this workspace is shown
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void saveStack();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  return (
    <div className="mc-stacks" role="region" aria-label="Tolerance stacks">
      <StackList />
      <div className="mc-stacks__center">{doc ? <StackEditor /> : <NoStack />}</div>
      <div className="mc-stacks__right">{doc ? <StackResultPane /> : <AboutPane />}</div>
    </div>
  );
}

function chooseFolder() {
  openFileDialog({
    title: "Choose a project (its folder holds stacks/) or a stack file",
    kinds: ["toml"],
    multi: false,
    confirmLabel: "Open",
    onPick: (paths) => {
      if (paths[0]) void openStackFile(paths[0]);
    },
  });
}

function StackList() {
  const folder = useStacks((s) => s.folder);
  const list = useStacks((s) => s.list);
  const listError = useStacks((s) => s.listError);
  const doc = useStacks((s) => s.doc);
  const unit = useUnit();
  const newOpen = useStacks((s) => s.newOpen);
  const dirty = useStacks((s) => s.dirty);
  const draftCompute = useStacks((s) => s.compute);
  return (
    <aside className="mc-stacks__list" aria-label="Stacks in this project">
      <div className="mc-stacks__listhead">
        <div className="mc-stacks__eyebrow">Tolerance stacks</div>
        <div className="mc-stacks__folder" data-tip={folder ?? undefined}>
          <FolderOpen size={13} aria-hidden />
          <span className="ellipsis">{folder ? basename(folder) : "No folder"}</span>
          <button type="button" className="mc-link-btn" onClick={chooseFolder}>
            change…
          </button>
        </div>
      </div>
      {list?.read_only && (
        <div className="mc-stacks__ro" role="note">
          <ShieldAlert size={13} aria-hidden /> Read-only location. Open the example as a working copy to edit.
        </div>
      )}
      {!folder && (
        <EmptyState icon={Calculator} title="No project folder" compact>
          Stacks live in a project folder (<span className="mono">stacks/</span>). Open a project, or choose one.
        </EmptyState>
      )}
      {listError && <div className="mc-stacks__err">{listError}</div>}
      {folder && !list && !listError && (
        <div className="faint small mc-stacks__none">
          <Spinner size={11} /> Reading the stacks…
        </div>
      )}
      {folder && list && (
        <ul className="mc-stacks__items">
          {list.stacks.map((saved) => {
            // the open stack's row follows its draft (labelled), so the list never contradicts the editor
            const live = doc?.path === saved.path && dirty && draftCompute;
            const s = live
              ? {
                  ...saved,
                  valid: draftCompute.valid,
                  problems: draftCompute.problems.length,
                  outcome: draftCompute.result?.outcome ?? null,
                  margin: draftCompute.result?.margin ?? null,
                }
              : saved;
            return (
            <li key={s.path}>
              <button
                type="button"
                className={cx("mc-stacks__item", doc?.path === s.path && "is-on")}
                onClick={() => void openStack(s.path)}
              >
                <span className="mc-stacks__itemtitle ellipsis">{s.title || s.id}</span>
                <span className="mc-stacks__itemmeta">
                  <span className="mono faint ellipsis">{s.id}</span>
                  {s.valid ? (
                    s.margin ? (
                      <span className="mono">
                        <Val n={s.margin} unit={unit} sign />
                      </span>
                    ) : (
                      <span className="faint">withheld</span>
                    )
                  ) : (
                    <span className="mc-stacks__probs">{s.problems} problem{s.problems === 1 ? "" : "s"}</span>
                  )}
                </span>
                {s.outcome && <span className={cx("mc-calc-chip", `is-${s.outcome}`)}>{OUTCOME_LABEL[s.outcome]}</span>}
                {s.valid && (s.verification === "refused" || s.verification === "disagrees") && (
                  <span className="mc-calc-chip is-open_band">{s.verification === "refused" ? "verification refused" : "verifier disagrees"}</span>
                )}
                {live && <span className="mc-chip-draft">unsaved draft</span>}
              </button>
            </li>
            );
          })}
          {list.stacks.length === 0 && <li className="faint small mc-stacks__none">No stacks in this project yet.</li>}
        </ul>
      )}
      {folder && !list?.read_only && (
        <div className="mc-stacks__new">
          {newOpen ? (
            <NewStackForm />
          ) : (
            <Button icon={Plus} size="sm" onClick={() => setNewOpen(true)}>
              New stack
            </Button>
          )}
        </div>
      )}
    </aside>
  );
}

function NewStackForm() {
  const [title, setTitle] = useState("");
  const [id, setId] = useState("");
  const [idTouched, setIdTouched] = useState(false);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => ref.current?.focus(), []);
  const autoId = title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .replace(/^(\d)/, "s_$1")
    .slice(0, 40);
  const sid = idTouched ? id : autoId;
  const ok = /^[a-z][a-z0-9_]{0,47}$/.test(sid) && title.trim().length > 0;
  return (
    <form
      className="mc-stacks__newform"
      onSubmit={(e) => {
        e.preventDefault();
        if (ok) void newStack(sid, title.trim());
      }}
    >
      <input
        ref={ref}
        className="mc-input"
        placeholder="Title, e.g. Lid rib to capacitor"
        aria-label="New stack title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <input
        className="mc-input mono"
        placeholder="file id"
        aria-label="New stack id"
        value={sid}
        onChange={(e) => {
          setIdTouched(true);
          setId(e.target.value);
        }}
      />
      <div className="mc-stacks__newbtns">
        <Button size="sm" variant="primary" type="submit" disabledReason={ok ? null : "a title and an id (a-z, 0-9, _) are needed"}>
          Create
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setNewOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function AuthorityNote({ compact }: { compact?: boolean }) {
  const a = useStacks((s) => s.compute?.authority ?? s.list?.authority ?? null);
  const enabled = a?.enabled === true;
  return (
    <div className={cx("mc-authority", compact && "is-compact", enabled && "is-enabled")} role="note">
      <ShieldAlert size={13} aria-hidden />
      <div>
        <div className="mc-authority__title">{enabled ? a?.label : "Calculation only"}</div>
        {!enabled && (
          <div className="mc-authority__body">
            An exact calculation, not a verdict of the checker. It changes no project status and approves nothing: no repair, no purchase, no manufacturing, no export.
          </div>
        )}
      </div>
    </div>
  );
}

function NoStack() {
  const folder = useStacks((s) => s.folder);
  const list = useStacks((s) => s.list);
  return (
    <div className="mc-stacks__empty">
      <EmptyState
        icon={Calculator}
        title={folder ? (!list ? "Reading the stacks…" : list.stacks.length ? "Choose a stack" : "No stacks yet") : "Tolerance stacks"}
        actions={
          folder ? (
            !list?.read_only && (
              <Button icon={Plus} variant="primary" onClick={() => setNewOpen(true)}>
                New stack
              </Button>
            )
          ) : (
            <Button icon={FolderOpen} onClick={chooseFolder}>
              Choose a project…
            </Button>
          )
        }
      >
        A stack is a chain of dimensions that vary independently within evidenced ranges, combined with signs into one
        quantity that must stay above a minimum (or below a maximum). The calculator finds the exact worst case, the
        dimensions that control it and the signed margin, and checks itself independently.
      </EmptyState>
    </div>
  );
}

function AboutPane() {
  return (
    <div className="mc-stacks__about">
      <AuthorityNote />
      <div className="mc-stacks__scope">
        <div className="label">Scope</div>
        <p>
          Sums of independent dimensions on
          closed intervals, rational coefficients, one explicit minimum or maximum, an explicit band δ ≥ 0.005 mm.
        </p>
        <div className="label">Not in scope</div>
        <p>
          Statistical (RSS) stacks, coupled or correlated dimensions (model them as one shared dimension), min/max
          expressions, CAD measurements, thread engagement, strength, and any approval of hardware.
        </p>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ editor

function StackEditor() {
  const doc = useStacks((s) => s.doc)!;
  const draft = useStacks((s) => s.draft);
  const dirty = useStacks((s) => s.dirty);
  const saving = useStacks((s) => s.saving);
  const c = useStacks((s) => s.compute);
  const unit = useUnit();
  const ro = !!doc.read_only;
  if (!draft) {
    return (
      <div className="mc-stacks__empty">
        <EmptyState icon={ShieldAlert} title="This file is not readable TOML">
          {c?.problems?.[0]?.message ?? "Fix the file by hand; the calculator reads it strictly."}
        </EmptyState>
      </div>
    );
  }
  return (
    <div className="mc-stack-ed">
      <header className="mc-stack-ed__head">
        <div className="mc-stack-ed__titlewrap">
          <TextField
            className="mc-stack-ed__title"
            value={draft.stack.title}
            ariaLabel="Stack title"
            placeholder="Stack title"
            onCommit={(v) => updateDraft((m) => ({ ...m, stack: { ...m.stack, title: v } }))}
          />
          <div className="mc-stack-ed__sub">
            <span className="mono faint" data-tip={doc.path}>
              stacks/{basename(doc.path)}
            </span>
            {dirty && <span className="mc-chip-draft">unsaved draft</span>}
            {doc.comments && <span className="faint small" data-tip="Saving rewrites the file canonically; the previous text, comments included, is kept in history/.">hand comments present</span>}
          </div>
        </div>
        <div className="mc-stack-ed__actions">
          <SegmentedControl
            size="sm"
            ariaLabel="Display unit"
            value={unit}
            onChange={(u) => setUnit(u)}
            options={UNITS.map((u) => ({ value: u.id, label: u.label, tip: `Show values in ${u.label}; values you type without a unit are stored in ${u.label}` }))}
          />
          <Button icon={RotateCcw} size="sm" variant="ghost" onClick={revertStack} disabledReason={dirty ? null : "no unsaved changes"}>
            Revert
          </Button>
          <Button
            icon={Save}
            size="sm"
            variant="primary"
            busy={saving}
            kbd="Mod+S"
            onClick={() => void saveStack()}
            disabledReason={ro ? "read-only location" : dirty ? null : "no unsaved changes"}
          >
            Save
          </Button>
          <IconButton icon={Trash2} size="sm" label="Move this stack to history" disabledReason={ro ? "read-only location" : null} onClick={() => void deleteStack(doc.path)} />
        </div>
      </header>

      {c?.expression && (
        <div className="mc-stack-ed__expr" aria-label="Stack expression">
          <span className="label">Stack</span>
          <code className="mono">{c.expression}</code>
        </div>
      )}

      <RequirementCard draft={draft} />
      <ChainTable draft={draft} />
      <SelectedDetail draft={draft} />
      <ProblemList />
    </div>
  );
}

function SourceEditor({
  value,
  onChange,
  label,
  allowEmpty,
}: {
  value: StackSource | null | undefined;
  onChange: (s: StackSource | null) => void;
  label: string;
  allowEmpty?: boolean;
}) {
  const s = value ?? {};
  const unit = useUnit();
  const set = (patch: Partial<StackSource>) => {
    const next: StackSource = { ...s, ...patch };
    if (next.kind !== "measurement") delete next.uncertainty;
    onChange(next);
  };
  return (
    <div className="mc-src" aria-label={label}>
      <select
        className="mc-select"
        value={s.kind ?? ""}
        aria-label={`${label}: kind`}
        onChange={(e) => (e.target.value === "" && allowEmpty ? onChange(null) : set({ kind: e.target.value }))}
      >
        {allowEmpty && <option value="">—</option>}
        {!s.kind && !allowEmpty && <option value="">choose…</option>}
        {SOURCE_KINDS.map((k) => (
          <option key={k.id} value={k.id}>
            {k.label}
          </option>
        ))}
      </select>
      <TextField value={s.ref} ariaLabel={`${label}: reference`} placeholder="reference (document, section, value)" onCommit={(v) => set({ ref: v })} />
      <TextField value={s.revision} ariaLabel={`${label}: revision`} placeholder={s.kind === "assumption" ? "revision (optional)" : "revision"} onCommit={(v) => set({ revision: v })} className="mc-src__rev" />
      {s.kind === "measurement" && (
        <QtyField value={s.uncertainty} unit={unit} ariaLabel={`${label}: uncertainty`} placeholder="± uncertainty" onCommit={(v) => set({ uncertainty: v })} width={96} />
      )}
    </div>
  );
}

function RequirementCard({ draft }: { draft: StackModel }) {
  const c = useStacks((s) => s.compute);
  const unit = useUnit();
  const rq = draft.requirement;
  const setRq = (patch: Partial<StackModel["requirement"]>) => updateDraft((m) => ({ ...m, requirement: { ...m.requirement, ...patch } }));
  const limitProblems = problemsAt(c, "requirement.limit");
  const bandProblems = problemsAt(c, "stack.band");
  return (
    <section className="mc-stack-card" aria-label="Requirement">
      <div className="mc-stack-card__head">
        <span className="label">Requirement</span>
        <span className="faint small">one explicit limit on the stack value</span>
      </div>
      <div className="mc-stack-req">
        <SegmentedControl
          size="sm"
          ariaLabel="Requirement kind"
          value={(rq.kind as "min" | "max") ?? "min"}
          onChange={(v) => setRq({ kind: v })}
          options={[
            { value: "min", label: "value ≥ minimum", tip: "A clearance, reserve or engagement that must stay at or above the limit" },
            { value: "max", label: "value ≤ maximum", tip: "An interference, protrusion or length that must stay at or below the limit" },
          ]}
        />
        <label className="mc-stack-field">
          <span>Limit</span>
          <QtyField value={rq.limit} unit={unit} ariaLabel="Limit" invalid={limitProblems.length > 0} onCommit={(v) => setRq({ limit: v })} />
        </label>
        <label className="mc-stack-field" data-tip="The decision band δ: margin ≥ +δ clears, margin < −δ violates, anything between stays open. Explicit, at least 0.005 mm for fit and geometric use.">
          <span>Band δ</span>
          <QtyField
            value={draft.stack.band}
            unit={unit}
            ariaLabel="Band"
            invalid={bandProblems.length > 0}
            onCommit={(v) => updateDraft((m) => ({ ...m, stack: { ...m.stack, band: v } }))}
          />
        </label>
      </div>
      <div className="mc-stack-req__src">
        <span className="faint small">Source of the limit</span>
        <SourceEditor value={rq.source} label="Requirement source" onChange={(s) => setRq({ source: s })} />
      </div>
    </section>
  );
}

function coefParts(coef: string | null | undefined): { sign: "+" | "−"; mag: string } {
  const t = (coef ?? "+1").trim();
  const neg = t.startsWith("-");
  const mag = t.replace(/^[+-]/, "").trim() || "1";
  return { sign: neg ? "−" : "+", mag };
}

function ChainTable({ draft }: { draft: StackModel }) {
  const c = useStacks((s) => s.compute);
  const savedDims = useStacks((s) => s.doc?.model?.dimensions ?? []);
  const selected = useStacks((s) => s.selected);
  const unit = useUnit();
  const dims = new Map(draft.dimensions.map((d) => [d.name, d]));
  const res = new Map((c?.result?.dimensions ?? []).map((d) => [d.name, d]));
  const firstTerm = new Map<string, number>();
  draft.terms.forEach((t, i) => {
    if (t.dimension && !firstTerm.has(t.dimension)) firstTerm.set(t.dimension, i);
  });
  return (
    <section className="mc-stack-card" aria-label="Dimension chain">
      <div className="mc-stack-card__head">
        <span className="label">Chain</span>
        <span className="faint small">signed terms, in order around the loop; dimensions vary independently</span>
      </div>
      <div className="mc-chain" role="table" aria-label="Chain terms">
        <div className="mc-chain__row mc-chain__row--head" role="row">
          <span role="columnheader">#</span>
          <span role="columnheader">sign</span>
          <span role="columnheader">dimension</span>
          <span role="columnheader" className="num">nominal</span>
          <span role="columnheader" className="num">tolerance</span>
          <span role="columnheader" className="num">lower</span>
          <span role="columnheader" className="num">upper</span>
          <span role="columnheader">source</span>
          <span role="columnheader" className="num" data-tip="The end of the range the worst case uses (the active endpoint)">worst case at</span>
          <span role="columnheader" className="num" data-tip="Change of the stack value at the worst case, relative to nominal">effect</span>
        </div>
        {draft.terms.map((t, i) => {
          const d = t.dimension ? dims.get(t.dimension) : null;
          const r = t.dimension ? res.get(t.dimension) : null;
          const repeated = !!t.dimension && firstTerm.get(t.dimension) !== i;
          const bad = (c?.problems ?? []).some((p) => p.path.startsWith(`term[${i + 1}]`) || (!!t.dimension && p.path.startsWith(`dimensions.${t.dimension}`)));
          return (
            <ChainRow
              key={i}
              i={i}
              t={t}
              d={d}
              r={r ?? null}
              repeated={repeated}
              selected={selected === i}
              unit={unit}
              bad={bad}
              staleSource={!!d && sourceUnchangedAfterEdit(d, savedDims.find((x) => x.name === d.name))}
            />
          );
        })}
        {draft.terms.length === 0 && (
          <div className="mc-chain__empty faint">No terms yet. Add the dimensions around the loop, each with its sign.</div>
        )}
      </div>
      <div className="mc-chain__add">
        <Button icon={Plus} size="sm" onClick={addDimension} tip="A dimension with a range and its source, entered as +1 (change the sign as needed)">
          Dimension
        </Button>
        <Button icon={Plus} size="sm" variant="ghost" onClick={addConstant} tip="A fixed length with its own source">
          Constant
        </Button>
      </div>
    </section>
  );
}

/** The range changed in the draft but its evidence did not: the designer should confirm the source still applies. */
function sourceUnchangedAfterEdit(d: StackDimensionModel, saved: StackDimensionModel | undefined): boolean {
  if (!saved) return false;
  const rangeChanged = d.nominal !== saved.nominal || d.lower !== saved.lower || d.upper !== saved.upper;
  const srcSame =
    JSON.stringify([d.source, d.source_lower, d.source_upper]) ===
    JSON.stringify([saved.source, saved.source_lower, saved.source_upper]);
  return rangeChanged && srcSame;
}

function ChainRow({
  i,
  t,
  d,
  r,
  repeated,
  selected,
  unit,
  bad,
  staleSource,
}: {
  i: number;
  t: StackTermModel;
  d: StackDimensionModel | null | undefined;
  r: DimResult | null;
  repeated: boolean;
  selected: boolean;
  unit: LenUnit;
  bad: boolean;
  staleSource?: boolean;
}) {
  const { sign, mag } = coefParts(t.coefficient);
  const isConst = t.constant !== undefined && t.constant !== null && !t.dimension;
  const toggleSign = () => setTerm(i, { coefficient: (sign === "+" ? "-" : "+") + mag });
  return (
    <div
      className={cx("mc-chain__row", selected && "is-selected", bad && "is-bad", r?.cancelled && "is-cancelled")}
      role="row"
      onClick={() => select(i)}
    >
      <span className="mono faint">{i + 1}</span>
      <span>
        {isConst ? (
          <span className="mono faint" data-tip="A constant carries its sign in its value">const</span>
        ) : (
          <button
            type="button"
            className={cx("mc-sign", sign === "−" && "is-neg")}
            aria-label={`Sign of term ${i + 1}: ${sign === "+" ? "plus" : "minus"} (click to reverse)`}
            onClick={(e) => {
              e.stopPropagation();
              toggleSign();
            }}
          >
            {sign}
            {mag !== "1" && <span className="mc-sign__mag">{mag}×</span>}
          </button>
        )}
      </span>
      <span className="mc-chain__dim">
        {isConst ? (
          <span className="ellipsis">{t.source?.ref || "constant"}</span>
        ) : (
          <>
            <span className="ellipsis">{d?.title || <span className="faint">untitled</span>}</span>
            <span className="mono faint small ellipsis">
              {t.dimension}
              {repeated && " · repeated"}
              {r?.cancelled && " · cancels"}
            </span>
          </>
        )}
      </span>
      {isConst ? (
        <>
          <span className="num" onClick={(e) => e.stopPropagation()}>
            <QtyField value={t.constant} unit={unit} ariaLabel={`Constant of term ${i + 1}`} onCommit={(v) => setTerm(i, { constant: v })} />
          </span>
          <span className="num faint">—</span>
          <span className="num faint">—</span>
          <span className="num faint">—</span>
          <span>
            <SourceChip s={t.source} />
          </span>
          <span className="num faint">fixed</span>
          <span className="num faint">—</span>
        </>
      ) : d ? (
        <DimCells d={d} r={r} unit={unit} repeated={repeated} staleSource={staleSource} />
      ) : (
        <span className="mc-chain__missing">undeclared dimension</span>
      )}
    </div>
  );
}

function DimCells({ d, r, unit, repeated, staleSource }: { d: StackDimensionModel; r: DimResult | null; unit: LenUnit; repeated: boolean; staleSource?: boolean }) {
  const mode = d._mode ?? "limits";
  const n = splitStored(d.nominal);
  const tol = n && d.lower && d.upper ? describeTolerance(n.num, splitStored(d.lower)?.num ?? "", splitStored(d.upper)?.num ?? "") : null;
  const setNominal = (v: string) => {
    const nn = splitStored(v);
    if (mode !== "limits" && nn && tol && splitStored(d.lower)?.unit === nn.unit) {
      const lim =
        tol.kind === "symmetric"
          ? symmetric(nn.num, tol.tol)
          : deviations(nn.num, tol.plus.replace(/^-/, ""), tol.minus.replace(/^-/, ""));
      if (lim) {
        setDimension(d.name, { nominal: v, lower: `${lim.lower} ${nn.unit}`, upper: `${lim.upper} ${nn.unit}` });
        return;
      }
    }
    setDimension(d.name, { nominal: v });
  };
  const stop = (e: React.MouseEvent) => e.stopPropagation();
  if (repeated) {
    return (
      <>
        <span className="num faint" style={{ gridColumn: "span 5" }}>
          same dimension as above (collected: net coefficient {r ? ratioText(r.net_coefficient) : "—"})
        </span>
        <span className="num">{r && <ActiveCell r={r} unit={unit} />}</span>
        <span className="num faint">—</span>
      </>
    );
  }
  return (
    <>
      <span className="num" onClick={stop}>
        <QtyField value={d.nominal} unit={unit} ariaLabel={`Nominal of ${d.name}`} onCommit={setNominal} />
      </span>
      <span className="num" onClick={stop}>
        <ToleranceCell d={d} unit={unit} />
      </span>
      <span className="num" onClick={stop}>
        <QtyField
          value={d.lower}
          unit={unit}
          readOnly={mode !== "limits"}
          ariaLabel={`Lower limit of ${d.name}`}
          onCommit={(v) => setDimension(d.name, { lower: v })}
        />
      </span>
      <span className="num" onClick={stop}>
        <QtyField
          value={d.upper}
          unit={unit}
          readOnly={mode !== "limits"}
          ariaLabel={`Upper limit of ${d.name}`}
          onCommit={(v) => setDimension(d.name, { upper: v })}
        />
      </span>
      <span className="mc-src-cell">
        {d.source ? (
          <SourceChip s={d.source} />
        ) : (
          <span className="mc-src-split">
            <SourceChip s={d.source_lower} prefix="L" />
            <SourceChip s={d.source_upper} prefix="U" />
          </span>
        )}
        {staleSource && (
          <span className="mc-src-check" data-tip="The range was edited but its evidence was not: confirm the source still supports the new values (or update the reference and revision)">
            check
          </span>
        )}
      </span>
      <span className="num">{r && <ActiveCell r={r} unit={unit} />}</span>
      <span className="num">{r && !r.cancelled ? <Val n={r.shift_from_nominal} unit={unit} sign unitSuffix={false} /> : <span className="faint">—</span>}</span>
    </>
  );
}

function ActiveCell({ r, unit }: { r: DimResult; unit: LenUnit }) {
  if (r.cancelled) return <span className="faint" data-tip="Net coefficient 0: the dimension cancels and cannot affect the result">cancels</span>;
  return (
    <span className={cx("mc-active", r.active === "upper" ? "is-up" : "is-down")} data-tip={`The worst case uses the ${r.active} end${r.widened ? " (widened by the measurement uncertainty)" : ""}`}>
      {r.active === "upper" ? <ArrowUp size={11} aria-hidden /> : <ArrowDown size={11} aria-hidden />}
      <Val n={r.active_value} unit={unit} unitSuffix={false} />
    </span>
  );
}

function ToleranceCell({ d, unit }: { d: StackDimensionModel; unit: LenUnit }) {
  const mode = d._mode ?? "limits";
  const n = splitStored(d.nominal);
  const lo = splitStored(d.lower);
  const hi = splitStored(d.upper);
  const tol = n && lo && hi && lo.unit === n.unit && hi.unit === n.unit ? describeTolerance(n.num, lo.num, hi.num) : null;
  const [t, setT] = useState<string | null>(null);
  const [p, setP] = useState<string | null>(null);
  const [m, setM] = useState<string | null>(null);
  const nUnit = n?.unit ?? (unit === "um" ? "um" : unit);
  if (mode === "limits") return <span className="faint mono" data-tip="Entered as limits">limits</span>;
  const apply = (lim: { lower: string; upper: string } | null) => {
    if (!lim || !n) return;
    setDimension(d.name, { lower: `${lim.lower} ${nUnit}`, upper: `${lim.upper} ${nUnit}` });
  };
  const num = (s: string) => parseQty(s, (nUnit === "mil" ? "thou" : nUnit) as LenUnit)?.num ?? s;
  if (mode === "symmetric") {
    const cur = tol?.kind === "symmetric" ? tol.tol : "";
    return (
      <span className="mc-tol">
        ±
        <input
          className="mc-input mono mc-qty mc-qty--tol"
          aria-label={`Symmetric tolerance of ${d.name}`}
          value={t ?? cur}
          placeholder="tol"
          onChange={(e) => setT(e.target.value)}
          onBlur={() => {
            if (t !== null && n) apply(symmetric(n.num, num(t.trim())));
            setT(null);
          }}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </span>
    );
  }
  const curP = tol ? (tol.kind === "symmetric" ? tol.tol : tol.plus) : "";
  const curM = tol ? (tol.kind === "symmetric" ? tol.tol : tol.minus) : "";
  return (
    <span className="mc-tol mc-tol--dev">
      <span>
        +
        <input
          className="mc-input mono mc-qty mc-qty--tol"
          aria-label={`Plus deviation of ${d.name}`}
          value={p ?? curP}
          onChange={(e) => setP(e.target.value)}
          onBlur={() => {
            if (p !== null && n) apply(deviations(n.num, num(p.trim()), curM.replace(/^-/, "")));
            setP(null);
          }}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </span>
      <span>
        −
        <input
          className="mc-input mono mc-qty mc-qty--tol"
          aria-label={`Minus deviation of ${d.name}`}
          value={m ?? curM}
          onChange={(e) => setM(e.target.value)}
          onBlur={() => {
            if (m !== null && n) apply(deviations(n.num, curP.replace(/^-/, ""), num(m.trim())));
            setM(null);
          }}
          onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        />
      </span>
    </span>
  );
}

function SourceChip({ s, prefix }: { s: StackSource | null | undefined; prefix?: string }) {
  const k = SOURCE_KINDS.find((x) => x.id === s?.kind);
  const missing = !s?.kind || !s?.ref || (s.kind !== "assumption" && !s.revision);
  return (
    <span
      className={cx("mc-srcchip", s?.kind === "assumption" && "is-assume", missing && "is-missing")}
      data-tip={s?.kind ? `${k?.label}: ${s.ref || "no reference"}${s.revision ? ` (${s.revision})` : ""}${s.uncertainty ? ` ± ${s.uncertainty}` : ""}` : "No source"}
    >
      {prefix && <span className="mc-srcchip__p">{prefix}</span>}
      {k?.short ?? "?"}
    </span>
  );
}

function SelectedDetail({ draft }: { draft: StackModel }) {
  const selected = useStacks((s) => s.selected);
  const c = useStacks((s) => s.compute);
  const unit = useUnit();
  if (selected === null || selected >= draft.terms.length) {
    return (
      <div className="mc-stack-hint faint small">
        Select a row to edit its dimension, tolerance entry and evidence. Every edit is recomputed exactly; Save writes
        the file.
      </div>
    );
  }
  const t = draft.terms[selected];
  const d = t.dimension ? draft.dimensions.find((x) => x.name === t.dimension) : null;
  const termProblems = problemsAt(c, `term[${selected + 1}]`);
  return (
    <section className="mc-stack-card mc-stack-detail" aria-label="Selected term">
      <div className="mc-stack-card__head">
        <span className="label">Term {selected + 1}</span>
        <span className="mc-stack-detail__tools">
          <IconButton icon={ArrowUp} size="sm" label="Move up" disabledReason={selected === 0 ? "first term" : null} onClick={() => moveTerm(selected, -1)} />
          <IconButton icon={ArrowDown} size="sm" label="Move down" disabledReason={selected === draft.terms.length - 1 ? "last term" : null} onClick={() => moveTerm(selected, 1)} />
          <Button icon={Trash2} size="sm" variant="ghost" onClick={() => removeTerm(selected)}>
            Remove term
          </Button>
        </span>
      </div>
      {t.dimension ? (
        <div className="mc-stack-grid">
          <label className="mc-stack-field">
            <span>Coefficient</span>
            <TextField
              mono
              value={t.coefficient}
              ariaLabel="Coefficient"
              placeholder="+1"
              onCommit={(v) => setTerm(selected, { coefficient: v.trim() })}
            />
            <small className="faint">dimensionless rational: +1, −1, 2, 1/2</small>
          </label>
          {d && (
            <>
              <label className="mc-stack-field">
                <span>Title</span>
                <TextField value={d.title} ariaLabel="Dimension title" placeholder="What is measured" onCommit={(v) => setDimension(d.name, { title: v })} />
              </label>
              <label className="mc-stack-field">
                <span>Name</span>
                <TextField
                  mono
                  value={d.name}
                  ariaLabel="Dimension name"
                  onCommit={(v) => {
                    const nv = v.trim();
                    if (nv && nv !== d.name) setDimension(d.name, { name: nv });
                  }}
                />
                <small className="faint">used by the terms; a-z, 0-9, _</small>
              </label>
              <div className="mc-stack-field">
                <span>Range entry</span>
                <SegmentedControl
                  size="sm"
                  ariaLabel="Range entry"
                  value={d._mode ?? "limits"}
                  onChange={(v) => setEntryMode(d.name, v)}
                  options={[
                    { value: "symmetric", label: "± tol", tip: "nominal ± tolerance (exact)" },
                    { value: "deviations", label: "+/− dev", tip: "nominal +upper / −lower deviations (exact)" },
                    { value: "limits", label: "limits", tip: "lower and upper limits directly (e.g. an allowance 0 to 0.15)" },
                  ]}
                />
              </div>
              <div className="mc-stack-field mc-stack-field--wide">
                <span>Evidence</span>
                <SegmentedControl
                  size="sm"
                  ariaLabel="Source form"
                  value={d.source ? "shared" : "split"}
                  onChange={(v) =>
                    v === "shared"
                      ? setDimension(d.name, { source: d.source_lower ?? d.source_upper ?? { kind: "drawing" }, source_lower: null, source_upper: null })
                      : setDimension(d.name, { source: null, source_lower: d.source ?? { kind: "drawing" }, source_upper: d.source ?? { kind: "drawing" } })
                  }
                  options={[
                    { value: "shared", label: "one source", tip: "Both limits come from one document" },
                    { value: "split", label: "per limit", tip: "The lower and upper limits come from different documents" },
                  ]}
                />
                {d.source ? (
                  <SourceEditor value={d.source} label="Source" onChange={(s) => setDimension(d.name, { source: s })} />
                ) : (
                  <>
                    <div className="mc-src-row">
                      <span className="faint small">lower</span>
                      <SourceEditor value={d.source_lower} label="Lower-limit source" onChange={(s) => setDimension(d.name, { source_lower: s })} />
                    </div>
                    <div className="mc-src-row">
                      <span className="faint small">upper</span>
                      <SourceEditor value={d.source_upper} label="Upper-limit source" onChange={(s) => setDimension(d.name, { source_upper: s })} />
                    </div>
                  </>
                )}
              </div>
              <label className="mc-stack-field mc-stack-field--wide">
                <span>Note</span>
                <TextField value={d.note} ariaLabel="Dimension note" placeholder="optional" onCommit={(v) => setDimension(d.name, { note: v || null })} />
              </label>
            </>
          )}
        </div>
      ) : (
        <div className="mc-stack-grid">
          <label className="mc-stack-field">
            <span>Constant</span>
            <QtyField value={t.constant} unit={unit} ariaLabel="Constant value" onCommit={(v) => setTerm(selected, { constant: v })} />
            <small className="faint">signed length, e.g. −0.33 mm</small>
          </label>
          <div className="mc-stack-field mc-stack-field--wide">
            <span>Source</span>
            <SourceEditor value={t.source} label="Constant source" onChange={(s) => setTerm(selected, { source: s })} />
          </div>
        </div>
      )}
      {termProblems.length > 0 && (
        <ul className="mc-stack-probs">
          {termProblems.map((m, k) => (
            <li key={k}>{m}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ProblemList() {
  const c = useStacks((s) => s.compute);
  const draft = useStacks((s) => s.draft);
  if (!c || !c.problems.length) return null;
  const termOf = (path: string): number | null => {
    const m = /^term\[(\d+)\]/.exec(path);
    if (m) return Number(m[1]) - 1;
    const d = /^dimensions\.([a-z0-9_]+)/.exec(path);
    if (d && draft) {
      const i = draft.terms.findIndex((t) => t.dimension === d[1]);
      return i >= 0 ? i : null;
    }
    return null;
  };
  return (
    <section className="mc-stack-card mc-stack-problems" aria-label="Problems">
      <div className="mc-stack-card__head">
        <span className="label">Not evaluated: {c.problems.length} problem{c.problems.length === 1 ? "" : "s"}</span>
        <span className="faint small">the calculator reads the file strictly; nothing is assumed</span>
      </div>
      <ul>
        {c.problems.map((p, k) => {
          const ti = termOf(p.path);
          return (
            <li key={k}>
              <button type="button" className="mc-stack-problem" onClick={() => ti !== null && select(ti)}>
                <code className="mc-code">{p.code}</code>
                <span>{p.message}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

// ------------------------------------------------------------------------------------------------ result

function StackResultPane() {
  const c = useStacks((s) => s.compute);
  const doc = useStacks((s) => s.doc)!;
  const dirty = useStacks((s) => s.dirty);
  const computing = useStacks((s) => s.computing);
  const stackError = useStacks((s) => s.error);
  const unit = useUnit();
  const r = c?.result ?? null;
  const saved = doc.compute?.result ?? null;
  return (
    <div className="mc-stack-res" aria-label="Calculation">
      <AuthorityNote compact />
      <section className="mc-res-card" aria-live="polite">
        <div className="mc-res-card__eyebrow">
          WORST-CASE MARGIN {computing && <Spinner size={11} label="recomputing" />}
        </div>
        {stackError && !c ? (
          <div className="mc-res-card__withheld" role="alert">
            <ShieldAlert size={14} aria-hidden /> Not computed for this draft: {stackError.replace(/[.?!]+$/, "")}. Nothing is shown until the
            server recomputes it (it retries when the window regains focus, or on the next edit).
            <Button size="sm" onClick={() => void computeNow()}>
              Retry
            </Button>
          </div>
        ) : !c?.valid ? (
          <div className="mc-res-card__none">Not evaluated: fix the problems listed under the chain.</div>
        ) : c.withheld ? (
          <>
            {c.verification?.status === "refused" && r?.margin && (
              <div className="mc-res-card__margin is-unverified" data-tip="A number only: the independent verification was refused, so no outcome is stated">
                <Val n={r.margin} unit={unit} sign />
                <span className="mc-calc-chip">UNVERIFIED number · independent check refused</span>
              </div>
            )}
            <div className="mc-res-card__withheld">
              <ShieldAlert size={14} aria-hidden /> Outcome withheld: {c.withheld}
            </div>
          </>
        ) : r ? (
          <>
            <div className="mc-res-card__margin">
              <Val n={r.margin} unit={unit} sign />
            </div>
            {r.outcome && (
              <div className={cx("mc-calc-chip", "is-large", `is-${r.outcome}`)} data-tip={c.outcome_text ?? undefined}>
                {OUTCOME_LABEL[r.outcome]}
              </div>
            )}
            {r.outcome === "open_assumption" && (
              <ul className="mc-res-assume">
                {r.assumptions.map((a, k) => (
                  <li key={k}>
                    rests on <span className="mono">{a.where}</span>: {a.ref}
                  </li>
                ))}
              </ul>
            )}
            <dl className="mc-res-dl">
              <dt>worst-case value</dt>
              <dd>
                {/* audit B06: state the measured value against the requirement, never an inequality that may be false */}
                <Val n={r.worst} unit={unit} /> against a <Val n={r.limit} unit={unit} />{" "}
                {r.kind === "min" ? "minimum" : "maximum"}
              </dd>
              <dt>band δ</dt>
              <dd>
                ± <Val n={r.band} unit={unit} />
              </dd>
              <dt>nominal value</dt>
              <dd>
                <Val n={r.nominal} unit={unit} /> <span className="faint">(margin <Val n={r.nominal_margin} unit={unit} sign unitSuffix={false} />)</span>
              </dd>
              <dt>{r.kind === "min" ? "largest value" : "smallest value"}</dt>
              <dd>
                <Val n={r.best} unit={unit} />
              </dd>
            </dl>
            {dirty && saved?.margin && r.margin && saved.margin.exact !== r.margin.exact && (
              <div className="mc-res-delta">
                draft vs saved: <Val n={saved.margin} unit={unit} sign /> → <Val n={r.margin} unit={unit} sign />
              </div>
            )}
          </>
        ) : null}
        {c?.verification && <VerificationLine v={c.verification} />}
      </section>
      {r && c?.valid && !c.withheld && (
        <>
          <MarginGauge />
          <Contributions />
          <WitnessTable />
        </>
      )}
      <RecordCard />
      <div className="mc-res-scope faint small">
        Scope: closed-box affine stack of independent dimensions (rc5 <span className="mono">stack.affine</span>). Exact
        rationals; the band rule is never applied to rounded values. Not claimed: geometry from CAD, statistics,
        engagement or strength, hardware approval.
      </div>
    </div>
  );
}

function VerificationLine({ v }: { v: NonNullable<StackCompute["verification"]> }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={cx("mc-verif", `is-${v.status}`)}>
      <button type="button" className="mc-verif__line" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <FileCheck2 size={13} aria-hidden />
        <span>
          Independent check{" "}
          <b>{v.status === "agrees" ? "agrees" : v.status === "refused" ? "refused" : "DISAGREES"}</b>
          {v.status === "agrees" && ` · ${v.corners.toLocaleString()} corner${v.corners === 1 ? "" : "s"} enumerated`}
        </span>
      </button>
      {open && (
        <div className="mc-verif__body">
          <div className="faint small">{v.method}</div>
          {v.reason && <div className="small">{v.reason}</div>}
          <ul>
            {v.checks.map((ch, k) => (
              <li key={k} className={ch.ok ? "" : "is-bad"}>
                {ch.ok ? "✓" : "✗"} {ch.check}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Number line: the achievable range of the stack value, the nominal, the limit and its ±δ band. */
function MarginGauge() {
  const r = useStacks((s) => s.compute?.result)!;
  const unit = useUnit();
  const W = 300;
  const geo = useMemo(() => {
    const v = (n: Num | null) => (n ? Number(n.decimal) : 0);
    const worst = v(r.worst);
    const best = v(r.best);
    const nom = v(r.nominal);
    const lim = v(r.limit);
    const band = v(r.band);
    const lo = Math.min(worst, best, lim - band, nom);
    const hi = Math.max(worst, best, lim + band, nom);
    const pad = (hi - lo || 1) * 0.12;
    const a = lo - pad;
    const b = hi + pad;
    const x = (t: number) => 10 + ((t - a) / (b - a)) * (W - 20);
    return { worst, best, nom, lim, band, x };
  }, [r]);
  const { x } = geo;
  const low = Math.min(geo.worst, geo.best);
  const high = Math.max(geo.worst, geo.best);
  return (
    <section className="mc-res-sec" aria-label="Stack value range">
      <div className="mc-res-sec__head">
        <span className="label">Stack value</span>
        <span className="faint small">range over the box · limit · ±δ</span>
      </div>
      <svg width="100%" viewBox={`0 0 ${W} 58`} preserveAspectRatio="xMinYMid meet" className="mc-gauge" role="img" aria-label="Range of the stack value against the limit">
        <rect x={x(geo.lim - geo.band)} y={8} width={Math.max(1, x(geo.lim + geo.band) - x(geo.lim - geo.band))} height={30} className="mc-gauge__band" />
        <line x1={x(geo.lim)} x2={x(geo.lim)} y1={4} y2={42} className="mc-gauge__limit" />
        <rect x={x(low)} y={18} width={Math.max(2, x(high) - x(low))} height={10} rx={2} className="mc-gauge__range" />
        <line x1={x(geo.nom)} x2={x(geo.nom)} y1={14} y2={32} className="mc-gauge__nom" />
        <circle cx={x(geo.worst)} cy={23} r={4} className="mc-gauge__worst" />
        <text x={x(geo.lim)} y={54} className="mc-gauge__txt" textAnchor="middle">
          limit
        </text>
        <text x={x(geo.worst)} y={12} className="mc-gauge__txt" textAnchor="middle">
          worst
        </text>
      </svg>
      <div className="mc-gauge__legend faint small">
        <span>
          <i className="sw sw--range" /> achievable range
        </span>
        <span>
          <i className="sw sw--nom" /> nominal
        </span>
        <span>
          <i className="sw sw--band" /> limit ± δ ({unitLabel(unit)})
        </span>
      </div>
    </section>
  );
}

function Contributions() {
  const r = useStacks((s) => s.compute?.result)!;
  const unit = useUnit();
  const rows = r.dimensions.filter((d) => !d.cancelled).sort((a, b) => Number(b.span.decimal) - Number(a.span.decimal));
  const max = Math.max(...rows.map((d) => Number(d.share.decimal)), 0.0001);
  return (
    <section className="mc-res-sec" aria-label="Controlling dimensions">
      <div className="mc-res-sec__head">
        <span className="label">Controlling dimensions</span>
        <span className="faint small">share of the total variation · margin per unit change</span>
      </div>
      <ul className="mc-contrib">
        {rows.map((d) => (
          <li key={d.name}>
            <div className="mc-contrib__top">
              <span className="ellipsis">{d.title || d.name}</span>
              <span className="mono small">{pct(d.share)}</span>
            </div>
            <div className="mc-contrib__bar">
              <span style={{ width: `${(Number(d.share.decimal) / max) * 100}%` }} />
            </div>
            <div className="mc-contrib__meta faint small">
              <span>
                worst at {d.active} end{d.widened ? " (widened)" : ""}
              </span>
              <span data-tip="How the worst-case margin changes per unit increase of this dimension's active limit">
                ∂margin = {ratioText(d.margin_sensitivity).replace(/^(?!−)/, "+")} per {unitLabel(unit)}
              </span>
            </div>
          </li>
        ))}
        {r.cancelled.length > 0 && (
          <li className="faint small">Cancelled (net coefficient 0): {r.cancelled.join(", ")}</li>
        )}
      </ul>
    </section>
  );
}

function WitnessTable() {
  const r = useStacks((s) => s.compute?.result)!;
  const unit = useUnit();
  return (
    <section className="mc-res-sec" aria-label="Witness">
      <div className="mc-res-sec__head">
        <span className="label">Witness</span>
        <span className="faint small">the corner that attains the worst case</span>
      </div>
      <table className="mc-witness">
        <tbody>
          {r.dimensions.map((d) => (
            <tr key={d.name}>
              <td className="mono">{d.name}</td>
              <td className="num">
                {d.cancelled ? <span className="faint">any (cancels)</span> : <Val n={r.witness[d.name]} unit={unit} />}
              </td>
              <td className="faint small">
                {d.cancelled
                  ? ""
                  : `${d.active} limit${
                      d.widened && d.active_source?.kind === "measurement"
                        ? " widened by the measurement uncertainty"
                        : d.active_source?.kind
                          ? ` · ${d.active_source.kind.replace("_", " ")}`
                          : ""
                    }`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function RecordCard() {
  const doc = useStacks((s) => s.doc)!;
  const dirty = useStacks((s) => s.dirty);
  const valid = useStacks((s) => s.compute?.valid);
  const rec = doc.record;
  const unit = useUnit();
  return (
    <section className="mc-res-sec" aria-label="Calculation record">
      <div className="mc-res-sec__head">
        <span className="label">Record</span>
        <Button
          size="sm"
          icon={FileCheck2}
          onClick={() => void recordStack()}
          disabledReason={doc.read_only ? "read-only location" : dirty ? "save first: a record binds the file on disk" : valid ? null : "the stack has problems"}
          tip="Write a dated record of this calculation (input text and hash, calculator and policy hash, nonce) to results/"
        >
          Record calculation
        </Button>
      </div>
      {rec ? (
        <div className={cx("mc-rec", `is-${rec.status.toLowerCase()}`)}>
          <span className="mc-rec__status">{rec.status === "matches" ? "matches the file on disk" : rec.status}</span>
          <span className="faint small">
            {rec.created_at ? new Date(rec.created_at).toLocaleString() : ""} · {rec.count ?? 1} record{(rec.count ?? 1) === 1 ? "" : "s"}
          </span>
          {rec.why && <span className="small">{rec.why}</span>}
          {rec.status !== "matches" && rec.recorded_margin && (
            <span className="small">
              recorded margin <Val n={rec.recorded_margin} unit={unit} sign /> is not the current calculation
            </span>
          )}
        </div>
      ) : (
        <div className="faint small">No recorded calculation. The screen always shows a fresh recomputation.</div>
      )}
    </section>
  );
}

export const _testing = { coefParts };
