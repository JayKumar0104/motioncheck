/** The project itself (its files, a file that was tried in place of one, groups, run options) and one check that has no finding yet. */
import { Copy, FileText, Pencil, Play, Trash2 } from "lucide-react";
import { forgetTried, setRunOptions, startRevision, useStore } from "../../store";
import { adoptInput, deleteCheck, duplicateCheck, startEdit, useAuthoring } from "../../authoring/store";
import { basename, dirname } from "../../format";
import { homePath } from "../../workflow/product";
import { Button, EmptyState } from "../controls/controls";
import { GroupsSection, makeWorkingCopy, PreservedSection } from "../authoring/ProjectChecks";
import { useCommand } from "../shell/useCommand";
import { aboutCheck, CHECK_QUESTION } from "../lib/checks";

export function ProjectView() {
  const doc = useAuthoring((s) => s.doc);
  const opts = useStore((s) => s.runOptions);
  const tried = useStore((s) => s.tried);
  const revise = useCommand("revise"), report = useCommand("export-report");
  if (!doc) return <EmptyState title="No project is open" compact>Create one from a STEP file, or open one.</EmptyState>;
  const bad = doc.parse_error ?? (doc.validation && !["ok", "empty"].includes(doc.validation.status) ? doc.validation.message : null);
  return (
    <div className="mc-detail">
      <div className="mc-detail__sec">
        <h3 className="mc-detail__headline">{doc.name || basename(doc.path)}</h3>
        <p className="muted small mc-path">{homePath(dirname(doc.path))}</p>
        {doc.read_only && (
          <div className="mc-note">
            <p>This project is read-only. {doc.read_only.split(". Open")[0]}.</p>
            <Button size="sm" icon={Copy} variant="primary" onClick={() => void makeWorkingCopy(doc.path)}>Make a working copy</Button>
          </div>
        )}
        {bad && <p className="mc-note mc-note--bad">The checker does not accept this project: {bad}</p>}
      </div>
      <div className="mc-detail__sec">
        <h4>STEP file{doc.inputs.length > 1 ? "s" : ""}</h4>
        {doc.inputs.map((i) => {
          const other = tried[i.role], along = Object.fromEntries(doc.inputs.filter((x) => x.role !== i.role && tried[x.role]).map((x) => [x.role, tried[x.role]]));
          return (
            <div key={i.role} className="mc-stack">
              <span data-tip={homePath(i.file)}>
                {doc.inputs.length > 1 ? `${i.role}: ` : ""}
                {basename(i.file)}
                {!i.exists && <b className="mc-text-fail"> is missing</b>}
              </span>
              {other && (
                <div className="mc-note" data-testid="tried">
                  <p>
                    Tried last: <b data-tip={homePath(other)}>{basename(other)}</b>. The project keeps {basename(i.file)}, and <i>Run checks</i> checks that one.
                  </p>
                  <div className="row">
                    <Button size="sm" onClick={() => void adoptInput(i.role, other)} disabledReason={doc.read_only ? "This project is read-only" : null} tip="The file is copied into the project; the requirements stay as they are. Nothing is run">Make it the project's file</Button>
                    <Button size="sm" variant="ghost" onClick={() => forgetTried(i.role)} tip="Only this note goes away; the result of the trial stays">Drop it</Button>
                  </div>
                </div>
              )}
              <Button size="sm" disabledReason={revise.disabledReason} onClick={() => startRevision(i.role)}>{other ? "Check the next revision…" : "Check a revised STEP…"}</Button>
              {Object.keys(along).length > 0 && (
                <Button size="sm" disabledReason={revise.disabledReason} onClick={() => startRevision(i.role, along)}>{`Check a revised STEP together with ${Object.values(along).map(basename).join(" and ")}…`}</Button>
              )}
            </div>
          );
        })}
        {opts.baseline && <p className="small muted">The next run is compared with {basename(opts.baseline)}.</p>}
      </div>
      <div className="mc-detail__sec">
        <GroupsSection key={doc.path} />
      </div>
      <div className="mc-detail__sec">
        <h4>Runs and report</h4>
        <label className="mc-checkline">
          <input type="checkbox" checked={opts.no_tolerance} onChange={(e) => setRunOptions({ no_tolerance: e.target.checked })} />
          <span>
            As drawn only, without tolerances
            <small>Faster. For a project with tolerances such a result never counts as current.</small>
          </span>
        </label>
        <Button size="sm" icon={FileText} {...report}>Export report…</Button>
      </div>
      <PreservedSection />
    </div>
  );
}

/** A check of the list that has no result yet: what it asks, and what can be done with it. */
export function CheckView() {
  const ref = useAuthoring((s) => s.focused);
  const c = useAuthoring((s) => s.doc?.checks.find((x) => x.ref === ref));
  const ro = useAuthoring((s) => !!s.doc?.read_only);
  const run = useCommand("run-check");
  if (!c) return null;
  return (
    <div className="mc-detail">
      <div className="mc-detail__sec">
        <h3 className="mc-detail__headline">{c.id}</h3>
        <p>{(c.form && CHECK_QUESTION[c.form]) ?? c.title}</p>
        <p className="muted">{aboutCheck(c)}</p>
        <p className="mc-note">Not checked yet. The view shows the parts: blue is what is checked, orange what it must keep clear of.</p>
      </div>
      <div className="mc-detail__sec mc-stack">
        <Button icon={Play} variant="primary" {...run}>Run checks</Button>
        <Button icon={Pencil} disabledReason={c.editable ? null : (c.not_editable_because ?? "There is no form for this check; it is kept as written")} onClick={() => startEdit(c)}>Edit…</Button>
        <Button icon={Copy} disabledReason={ro ? "This project is read-only" : null} onClick={() => void duplicateCheck(c)}>Duplicate</Button>
        <Button icon={Trash2} disabledReason={ro ? "This project is read-only" : null} onClick={() => void deleteCheck(c)}>Delete</Button>
      </div>
    </div>
  );
}
