/** Parts of the project view: working copies of read-only projects, groups of parts that move together, and what of the project file has no form. */
import { useEffect, useRef, useState } from "react";
import { Lock, Pencil, Plus, Trash2 } from "lucide-react";
import { deleteGroup, groupName, openGroupForm, putGroup, solidsOfRef, useAuthoring } from "../../authoring/store";
import { useStore } from "../../store";
import { api } from "../../api";
import { Button, IconButton, SectionLabel } from "../controls/controls";
import { useModelNames } from "../lib/names";

export async function makeWorkingCopy(path: string): Promise<void> {
  try {
    const c = await api.projectCopy(path);
    const { openProject: op, toast: t } = await import("../../store");
    await op(c.project);
    t("info", `Working copy: ${c.folder}. The original is unchanged.`);
  } catch (e) {
    const { reportError } = await import("../../store");
    reportError("Could not make a working copy", e);
  }
}

interface GroupForm {
  name: string;
  basis: string;
  replace: string | null;
  ticked: string[];
}

export function GroupsSection() {
  const doc = useAuthoring((s) => s.doc)!;
  const sel = useStore((s) => s.selection.solids);
  const solids = useStore((s) => s.model?.info.solids);
  const [form, setForm] = useState<null | GroupForm>(null);
  const type = (f: GroupForm) => (setForm(f), useAuthoring.setState({ groupTyped: true })); // asked about before the project is left
  useEffect(() => {
    if (!form) useAuthoring.setState({ groupTyped: false });
  }, [form]);
  useEffect(() => () => useAuthoring.setState({ groupTyped: false }), []);
  const asked = useAuthoring((s) => s.groupForm);
  const box = useRef<HTMLDivElement>(null);
  const change = (name: string) => setForm({ name, basis: doc.groups.find((g) => g.name === name)?.basis ?? "", replace: name, ticked: solidsOfRef({ group: name }) });
  useEffect(() => {
    if (!asked) return;
    if (typeof asked === "string") change(asked);
    else setForm((f) => f ?? { name: "", basis: "", replace: null, ticked: sel });
    openGroupForm(false);
  }, [asked]);
  const open = form ? (form.replace ?? "new") : null;
  useEffect(() => {
    if (open) box.current?.scrollIntoView?.({ block: "nearest" });
  }, [open]);
  const label = useModelNames();
  const ro = doc.read_only;
  const newReason = ro ? "read-only project" : !solids ? "open the project's STEP file first" : null;
  const users = form?.replace ? (doc.groups.find((g) => g.name === form.replace)?.used_by ?? []).map((u) => u.split(/[:/]/).pop()) : [];
  const groupWhy = !form ? null
    : form.ticked.length < 2 ? "A group has two or more parts: tick them."
    : form.replace ? null
    : !groupName(form.name) ? "Give the group a name."
    : doc.groups.some((g) => g.name === groupName(form.name)) ? `There is a group ${groupName(form.name)} already.`
    : null;
  return (
    <>
      <SectionLabel
        right={
          <Button
            size="sm"
            variant="subtle"
            icon={Plus}
            disabledReason={newReason}
            tip="A rigid group moves (or bears) as one body"
            onClick={() => setForm({ name: "", basis: "", replace: null, ticked: sel })}
          >
            Group
          </Button>
        }
      >
        Parts that move together
      </SectionLabel>
      {form && (
        <div className="mc-groupform" ref={box} data-testid="group-form">
          <p>{form.replace ? <>Parts of the group <b className="mono">{form.replace}</b>. Tick a part to add it, take the tick away to remove it.</> : "Tick every part that moves with the others."}</p>
          <ul className="mc-ticks" aria-label="Parts of the group">
            {(solids ?? []).map((x) => (
              <li key={x.key}>
                <label>
                  <input type="checkbox" checked={form.ticked.includes(x.key)} onChange={(e) => type({ ...form, ticked: e.target.checked ? [...form.ticked, x.key] : form.ticked.filter((k) => k !== x.key) })} />
                  <span className="ellipsis" data-tip={label(x.key)}>{label(x.key)}</span>
                </label>
              </li>
            ))}
          </ul>
          <p className="small" role="status">{form.ticked.length ? `Moves together: ${form.ticked.map(label).join(", ")} (${form.ticked.length})` : "No part is ticked."}</p>
          {!form.replace && (
            <input
              className="mc-input"
              placeholder="Name, for example Service tray"
              aria-label="Group name"
              value={form.name}
              onChange={(e) => type({ ...form, name: e.target.value })}
            />
          )}
          <input
            className="mc-input"
            placeholder="Why do these parts move together? (optional)"
            aria-label="Group basis"
            value={form.basis}
            onChange={(e) => type({ ...form, basis: e.target.value })}
          />
          {!form.replace && groupName(form.name) && groupName(form.name) !== form.name && <div className="small faint">It will be called <b className="mono">{groupName(form.name)}</b> in the project file.</div>}
          {users.length > 0 && <div className="small mc-text-warn">Used by {users.join(", ")}: this changes what moves there, too. Run the checks again afterwards.</div>}
          {groupWhy && <div className="small mc-text-warn" role="status">{groupWhy}</div>}
          <div className="row">
            <Button
              size="sm"
              variant="primary"
              disabledReason={groupWhy}
              onClick={() =>
                void putGroup(form.replace ?? groupName(form.name), form.ticked.map((k) => ({ solid: k })), form.basis || null, form.replace, doc.path).then(
                  (ok) => ok && setForm(null),
                )
              }
            >
              {form.replace ? "Save its parts" : "Create group"}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setForm(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {doc.groups.length === 0 && !form && (
        <div className="mc-hint small faint">
          None. Parts that move together (a PCB with its connectors, a lid with its screws) can be grouped and used as
          the moving part of a motion check.
        </div>
      )}
      {doc.groups.map((g) => (
        <div key={g.name} className="mc-group">
          <div className="row">
            <span className="mono small">{g.name}</span>
            <span className="faint small">{g.members.length} parts</span>
            <span className="spacer" />
            <IconButton
              icon={Pencil}
              size="sm"
              label={`Change the parts of ${g.name}`}
              disabledReason={newReason}
              onClick={() => change(g.name)}
            />
            <IconButton
              icon={Trash2}
              size="sm"
              label={`Delete ${g.name}`}
              disabledReason={ro ? "read-only project" : g.used_by?.length ? `used by ${g.used_by.join(", ")}` : null}
              onClick={() => void deleteGroup(g.name)}
            />
          </div>
          <div className="faint small ellipsis" data-tip={`${g.members.join(", ")}${g.basis ? `\n\n${g.basis}` : ""}`}>
            {g.members.join(", ")}
          </div>
          {g.used_by && g.used_by.length > 0 && (
            <div className="faint small ellipsis">used by {g.used_by.map((u) => u.split(/[:/]/).pop()).join(", ")}</div>
          )}
        </div>
      ))}
    </>
  );
}

export function PreservedSection() {
  const doc = useAuthoring((s) => s.doc)!;
  if (!doc.preserved.length) return null;
  return (
    <details className="mc-preserved">
      <summary className="small">
        <Lock size={11} aria-hidden /> {doc.preserved.length} item{doc.preserved.length > 1 ? "s" : ""} kept exactly as written
      </summary>
      {doc.preserved.map((p) => (
        <div key={p.ref} className="mc-preserved__item">
          <div className="small">{p.what}</div>
          <div className="faint small">{p.why}</div>
        </div>
      ))}
    </details>
  );
}

