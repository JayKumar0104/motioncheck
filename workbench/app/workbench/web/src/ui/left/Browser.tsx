/** The one tree at the left: parts, groups of parts that move together, and checks with their last verdict. What is picked in the view is marked
 * here and the other way round. */
import { useMemo, useRef, useState } from "react";
import { ChevronRight, CircleDashed, Ellipsis, Group as GroupIcon, Plus } from "lucide-react";
import type { EvidenceDoc, Finding } from "../../contract";
import {
  activeDoc,
  bothOf,
  escape,
  fitKeys,
  fitsView,
  isolate,
  selectFinding,
  selectSolids,
  setActiveDoc,
  setRightTab,
  useStore,
} from "../../store";
import { findingLabel, groupFindings, halvesOf, isOptional, oneVerdict, resolveSelectors, statedFinding, verdictRank } from "../../store/logic";
import { isConditional } from "../../store/tracks";
import { FORMS, NEW_FORMS } from "../../authoring/forms";
import { deleteCheck, openGroupForm, deleteGroup, duplicateCheck, focusCheck, startEdit, startNew, useAuthoring } from "../../authoring/store";
import type { AuthoringDoc, CheckView } from "../../authoring/types";
import { kindText } from "../../workflow/story";
import { cx, IconButton, VerdictBadge } from "../controls/controls";
import { Menu, type MenuItem } from "../controls/overlays";
import { verdictTip } from "../lib/labels";
import { useRecorded } from "../lib/recorded";
import { command } from "../shell/actions";
import { useCommand } from "../shell/useCommand";
import { aboutCheck, CHECK_ICON, CHECK_QUESTION } from "../lib/checks";
import { Parts } from "./AssemblyPanel";

export function Section({ title, count, action, children, className }: { title: string; count?: number; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  const [open, setOpen] = useState(true);
  return (
    <section className={cx("mc-tree-sec", !open && "is-closed", className)} aria-label={title}>
      <div className="mc-tree-sec__head">
        <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
          <ChevronRight size={13} strokeWidth={2} aria-hidden className="mc-tree-sec__chev" />
          {title}
          {count !== undefined && <span className="mc-tree-sec__n">{count}</span>}
        </button>
        {action}
      </div>
      {open && <div className="mc-tree-sec__body">{children}</div>}
    </section>
  );
}

export function Browser() {
  const doc = useAuthoring((s) => s.doc);
  const project = useStore((s) => s.project);
  const solids = useStore((s) => s.model?.info.solids.length);
  const own = doc && project && doc.path === project.path ? doc : null;
  const result = useStore(activeDoc);
  const both = useStore(bothOf);
  return (
    <div className="mc-browser">
      <Section title="Parts" count={solids} className="mc-tree-sec--parts">
        <Parts />
      </Section>
      {own && own.groups.length > 0 && (
        <Section title="Groups" count={own.groups.length}>
          <Groups doc={own} />
        </Section>
      )}
      {(project || result) && (
        <Section title="Checks" count={own ? own.checks.length : result?.findings.length} action={own && <AddCheck />} className="mc-tree-sec--checks">
          {both && <p className="mc-of small" data-testid="checks-of">Verdicts of {both}</p>}
          <Checks doc={own} />
        </Section>
      )}
    </div>
  );
}

/** Add a check: the question first, the kind under it. */
export function checkMenu(): MenuItem[] {
  return NEW_FORMS.map((f) => ({ id: f, label: FORMS[f].title, detail: CHECK_QUESTION[f], icon: CHECK_ICON[f], disabledReason: command("add-" + f).unavailable(useStore.getState()), onSelect: () => startNew(f) }));
}
function AddCheck() {
  const add = useCommand("add-clearance");
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  return (
    <span ref={ref}>
      <IconButton icon={Plus} size="sm" label="Add a check" onClick={() => setOpen(true)} disabledReason={add.disabledReason} />
      {open && <Menu anchor={ref} ariaLabel="Add a check" onClose={() => setOpen(false)} items={checkMenu()} />}
    </span>
  );
}

function Groups({ doc }: { doc: AuthoringDoc }) {
  const info = useStore((s) => s.model?.info);
  const sel = useStore((s) => s.selection.solids);
  const [menu, setMenu] = useState<{ name: string; x: number; y: number } | null>(null);
  const members = (name: string) => {
    if (!info) return [];
    const g = doc.groups.find((x) => x.name === name)!;
    return g.members.flatMap((a) => {
      const p = doc.parts.find((x) => x.alias === a);
      const slot = Math.max(1, doc.inputs.findIndex((i) => i.role === p?.input) + 1);
      return p ? resolveSelectors(p.select.map((x) => (x.startsWith("@") || info.files.length < 2 ? x : `@${slot}:${x}`)), info) : [];
    });
  };
  return (
    <ul>
      {doc.groups.map((g) => {
        const keys = members(g.name);
        const on = keys.length > 0 && keys.length === sel.length && keys.every((k) => sel.includes(k));
        return (
          <li key={g.name} className={cx("mc-node", on && "is-selected")}>
            <button type="button" className="mc-node__main" onClick={() => (selectSolids(keys), setRightTab("inspector"))} data-tip={`${g.members.join(", ")}${g.basis ? `\n${g.basis}` : ""}`}>
              <GroupIcon size={15} strokeWidth={1.75} aria-hidden />
              <span className="ellipsis">{g.name}</span>
              <small>{g.members.length} parts move together</small>
            </button>
            <IconButton icon={Ellipsis} size="sm" label={`More for ${g.name}`} onClick={(e) => setMenu({ name: g.name, x: e.clientX, y: e.clientY })} />
          </li>
        );
      })}
      {menu && (
        <Menu
          anchor={menu}
          ariaLabel={`Group ${menu.name}`}
          onClose={() => setMenu(null)}
          items={[
            { id: "iso", label: "Isolate", onSelect: () => isolate(members(menu.name)) },
            { id: "fit", label: "Fit", onSelect: () => fitKeys(members(menu.name)) },
            { id: "edit", label: "Change its parts…", onSelect: () => (selectSolids(members(menu.name)), setRightTab("project"), openGroupForm(menu.name)), disabledReason: doc.read_only ? "This project is read-only" : null },
            {
              id: "del", label: "Delete", onSelect: () => void deleteGroup(menu.name),
              disabledReason: doc.read_only ? "This project is read-only" : doc.groups.find((g) => g.name === menu.name)?.used_by?.length ? "A check uses it" : null,
            },
          ]}
        />
      )}
    </ul>
  );
}

interface Row {
  key: string;
  label: string;
  about: string;
  kind: string;
  depth: number;
  finding: Finding | null;
  check: CheckView | null;
  /** a half of a check with tolerances: words, no verdict of its own */
  half?: boolean;
}

/** The checks of the project with the verdicts of its open result; for a result without its project, what the result lists. */
/** Checks of one procedure that all start from the same state are no sequence: the form puts every movement into one procedure (second cold user, 9). */
export const independent = (ops: { state?: string | null; spec?: { state?: string | null } | null }[]): boolean => new Set(ops.map((o) => o.spec?.state ?? o.state ?? "")).size === 1;

export function useCheckRows(doc: AuthoringDoc | null): { rows: Row[]; path: string | null } {
  const active = useStore(activeDoc);
  // the same document as the model, always: a result whose model is not in the view gives no verdict here (critic's third look, 1)
  const ev = useStore((s) => {
    const mine = (d: EvidenceDoc) => (!doc || d.project?.file === doc.path) && d.findings.length > 0 && fitsView(s, d);
    return active && mine(active) ? active : active || s.comparedIn ? null : ([...s.docs].reverse().find(mine) ?? null);
  });
  return useMemo(() => {
    const rows: Row[] = [];
    const told = new Set<string>();
    if (doc) {
      const add = (c: CheckView, depth: number) => {
        const fs = (ev?.findings ?? [])
          .filter((f) => (c.container === "requirement" ? f.requirement_id === c.id && f.aspect !== "procedure" : f.procedure === c.procedure && f.operation === c.id))
          .sort((a, b) => verdictRank(a.verdict) - verdictRank(b.verdict));
        fs.forEach((f) => told.add(f.id));
        rows.push({ key: c.ref, label: c.id, about: aboutCheck(c), kind: c.form ?? "", depth, finding: fs[0] ? statedFinding(ev!.findings, fs[0]) : null, check: c });
        if (fs[0]) for (const h of halvesOf(ev!.findings, fs[0])) rows.push({ key: `${c.ref} ${h.text}`, label: h.text, about: "", kind: "", depth: depth + 1, finding: h.finding, check: null, half: true });
      };
      doc.checks.filter((c) => c.container === "requirement").forEach((c) => add(c, 0));
      for (const p of doc.procedures) {
        const ops = doc.checks.filter((c) => c.container === "operation" && c.procedure === p.id);
        if (!ops.length) continue;
        const head = ev?.findings.find((f) => f.procedure === p.id && f.aspect === "procedure" && !f.operation) ?? null;
        if (head) told.add(head.id);
        // a sequence of one step is that step
        const says = (o: CheckView) => (ev?.findings ?? []).filter((f) => f.procedure === p.id && f.operation === o.id);
        // what the whole says beyond its checks is never left out
        const more = !!head && head.verdict !== "PASS" && ops.every((o) => says(o).every((f) => f.verdict === "PASS"));
        const inOrder = ops.length > 1 && (!independent(ops) || more);
        if (inOrder) rows.push({ key: "p:" + p.id, label: p.id, about: `${ops.length} steps in order`, kind: "procedure", depth: 0, finding: head, check: null });
        ops.forEach((c) => add(c, inOrder ? 1 : 0));
      }
    }
    for (const g of groupFindings(oneVerdict((ev?.findings ?? []).filter((f) => !told.has(f.id))))) {
      if (g.head) rows.push({ key: g.head.id, label: findingLabel(g.head), about: kindText("procedure"), kind: "procedure", depth: 0, finding: g.head, check: null });
      for (const { finding: f, depth } of g.items) {
        rows.push({ key: f.id, label: findingLabel(f), about: kindText(f.kind) + (f.aspect === "tolerance" ? ", with tolerances" : ""), kind: f.kind, depth, finding: f, check: null });
        for (const h of halvesOf(ev!.findings, f)) rows.push({ key: `${f.id} ${h.text}`, label: h.text, about: "", kind: "", depth: depth + 1, finding: h.finding, check: null, half: true });
      }
    }
    return { rows, path: ev?.source.path ?? null };
  }, [doc, ev]);
}

function Checks({ doc }: { doc: AuthoringDoc | null }) {
  const { rows, path } = useCheckRows(doc);
  const activeId = useStore((s) => s.activeFindingId);
  const focused = useAuthoring((s) => s.focused);
  const editing = useAuthoring((s) => s.editor?.replace ?? null);
  const shown = useStore((s) => !!s.preview?.fromCheck);
  const recorded = useRecorded(path);
  const [menu, setMenu] = useState<{ c: CheckView; x: number; y: number } | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const isOn = (r: Row) => (r.check && editing === r.check.ref) || (r.finding ? r.finding.id === activeId : !!r.check && focused === r.check.ref && shown);
  const pick = async (r: Row) => {
    if (r.finding && path) {
      if (useStore.getState().activeDocPath !== path) await setActiveDoc(path);
      setRightTab("findings");
      selectFinding(r.finding.id);
    } else if (r.check) {
      if (useStore.getState().activeFindingId) escape();
      setRightTab("inspector");
      await focusCheck(r.check);
    }
  };
  const onKey = (e: React.KeyboardEvent) => {
    const i = rows.findIndex(isOn);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const n = i < 0 ? 0 : Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)));
      if (rows[n]) void pick(rows[n]);
    } else if (e.key === "Enter" && rows[i]?.check) startEdit(rows[i].check!);
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  if (!rows.length)
    return <p className="mc-hint">{doc ? "No check yet. A check says how much room two parts need, at rest or on their way." : "This result lists no checks."}</p>;
  return (
    <div className="mc-checks" role="listbox" aria-label="Checks" tabIndex={0} ref={ref} onKeyDown={onKey} aria-activedescendant={rows.some(isOn) ? "check-" + rows.findIndex(isOn) : undefined}>
      {rows.map((r, i) => {
        const I = CHECK_ICON[r.kind] ?? null;
        return (
          <div
            key={r.key}
            id={"check-" + i}
            role="option"
            aria-selected={!!isOn(r)}
            data-check={r.label}
            className={cx("mc-node mc-node--check", isOn(r) && "is-selected")}
            style={{ paddingLeft: 10 + r.depth * 14 }}
            onClick={() => void pick(r)}
            onDoubleClick={() => r.check && startEdit(r.check)}
          >
            {I && <I size={15} strokeWidth={1.75} aria-hidden className="mc-node__icon" />}
            <span className="mc-node__text">
              <span className="ellipsis" data-tip={r.label}>{r.label}</span>
              {(r.about || (r.finding && (recorded || isOptional(r.finding)))) && <small className="ellipsis" data-tip={r.about || undefined}>{r.finding && isOptional(r.finding) ? "not required" : ""}{r.finding && isOptional(r.finding) && (recorded || r.about) ? ", " : ""}{recorded && r.finding ? "as recorded" : r.about}</small>}
            </span>
            {r.finding && !r.half ? (
              <span data-testid="tree-verdict"><VerdictBadge verdict={r.finding.verdict} size="xs" short conditional={isConditional(r.finding)} recorded={recorded ? "stated" : false} tip={verdictTip(r.finding)} /></span>
            ) : r.check ? (
              <CircleDashed size={15} strokeWidth={1.75} className="mc-node__none" role="img" aria-label="Not checked yet" data-tip="Not checked yet" />
            ) : null}
            {r.check && (
              <IconButton
                icon={Ellipsis}
                size="sm"
                label={`More for ${r.label}`}
                className="mc-node__more"
                onClick={(e) => {
                  e.stopPropagation();
                  const b = e.currentTarget.getBoundingClientRect();
                  setMenu({ c: r.check!, x: b.left, y: b.bottom + 2 });
                }}
              />
            )}
          </div>
        );
      })}
      {menu && (
        <Menu
          anchor={menu}
          ariaLabel={`Check ${menu.c.id}`}
          onClose={() => setMenu(null)}
          items={[
            { id: "edit", label: "Edit…", disabledReason: menu.c.editable ? null : (menu.c.not_editable_because ?? "There is no form for this check; it is kept as written"), onSelect: () => startEdit(menu.c) },
            { id: "dup", label: "Duplicate", disabledReason: doc?.read_only ? "This project is read-only" : null, onSelect: () => void duplicateCheck(menu.c) },
            { id: "del", label: "Delete", disabledReason: doc?.read_only ? "This project is read-only" : null, onSelect: () => void deleteCheck(menu.c) },
          ]}
        />
      )}
    </div>
  );
}
