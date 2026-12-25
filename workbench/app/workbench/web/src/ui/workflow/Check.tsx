/** Before a run: everything it needs is looked at (the folder it writes to, the saved project, the open form). It starts by itself when nothing is in
 * the way; the dialog comes up with the reason when something is, or when the user asked for the options. */
import { useEffect, useRef, useState } from "react";
import { Dialog } from "../controls/overlays";
import { openFileDialog, openProject, setRightTab, setRunOptions, useStore } from "../../store";
import { useAuthoring } from "../../authoring/store";
import { api } from "../../api";
import { basename, dirname } from "../../format";
import { decide, usePreflight } from "../../workflow/preflight";
import { client } from "../../workflow/api";
import { destinationText, displayPath, type Destination } from "../../workflow/product";

/** Phase 15: the home folder shown as "~" in paths on screen. */
export function useHomePath() {
  const home = useStore((s) => (s.health as { home?: string } | null)?.home ?? null);
  return (p: string | null | undefined) => displayPath(p, home);
}
import { change } from "../../workflow/modules";

const close = () => decide();
export function Preflight() {
  const req = usePreflight((s) => s.pending?.req);
  const ask = usePreflight((s) => !!s.pending?.ask);
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!req) return;
    const t = setTimeout(() => setSlow(true), 1500); // what takes longer is said
    return () => clearTimeout(t);
  }, [req]);
  const project = useStore((s) => s.project);
  const doc = useAuthoring((s) => s.doc);
  const dirty = useAuthoring((s) => s.editor?.dirty);
  const [record, set] = useState<{ req?: typeof req; sha?: string; error?: string }>({});
  const disk = record.req === req ? record : {};
  const [dest, setDest] = useState<{ req?: typeof req; d?: Destination; error?: string }>({});
  const where = dest.req === req ? dest : {};
  const show = useHomePath();
  const runRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!req) return;
    let live = true;
    setDest({});
    client
      .destination(req.project, req.out)
      .then((d) => live && setDest({ req, d }))
      .catch((e) => live && setDest({ req, error: e instanceof Error ? e.message : String(e) }));
    return () => {
      live = false;
    };
  }, [req]);
  const destination = destinationText(where.d, where.error);
  useEffect(() => {
    if (!req) return;
    let live = true;
    set({});
    api
      .authoringDoc(req.project)
      .then((d) => {
        if (live)
          set({
            req,
            sha: d.sha256,
            error:
              d.read_only ||
              d.parse_error ||
              (d.validation && d.validation.status !== "ok" ? d.validation.message : undefined),
          });
      })
      .catch((e) => {
        if (live) set({ req, error: String(e) });
      });
    return () => {
      live = false;
    };
  }, [req]);
  const ready = !!req && destination.ok === true && !!disk.sha;
  const changed = !!req && !!disk.sha && (doc?.path !== req.project || doc.sha256 !== disk.sha);
  const reason = dirty
    ? "The open check is not saved. Save it, or cancel it, then run again."
    : destination.ok === false
      ? "The result cannot be written to its folder (the reason is below)."
      : destination.ok === null
        ? "Checking the results folder…"
    : project?.path !== req?.project
      ? "Another project was opened. Open the one you want to check."
      : disk.error ||
        (!disk.sha
          ? "Checking saved project…"
          : changed
            ? "The project file was changed outside of this window. Reload it and look at its checks first."
            : "");
  const waiting = !reason ? false : destination.ok === null || (!disk.error && !disk.sha);
  const go = useRef(() => undefined as void);
  go.current = () => {
    decide(true);
    change({ module: "autoscan", step: 0 });
    setRightTab("guide"); // the running check, with its progress and Cancel, is the next step
  };
  // Everything the dialog would show has been looked at: the destination, the saved file, the open form. Nothing is in the way: the run starts
  useEffect(() => {
    if (!ready || reason) return;
    if (ask) runRef.current?.focus();
    else go.current();
  }, [ready, reason, ask]);
  if (!req || (!ask && (waiting ? !slow : !reason))) return null;
  return (
    <Dialog
      title={ask ? "Run with options" : "The checks cannot start yet"}
      onClose={close}
      width={540}
      footer={
        <div className="wf-row wf">
          <button onClick={close}>Cancel</button>
          {changed && !dirty && (
            <button
              onClick={() => {
                close();
                void openProject(req.project);
              }}
            >
              Reload project
            </button>
          )}
          <button
            ref={runRef}
            className="wf-primary"
            disabled={!!reason}
            onClick={() => go.current()}
          >
            Run checks
          </button>
        </div>
      }
    >
      <div className="wf wf-stack wf-pad">
        {reason && (
          <p role="alert" className="wf-warn">
            {reason}
          </p>
        )}
        <div>
          {doc?.checks.length ?? 0} {doc?.checks.length === 1 ? "check" : "checks"} of <span data-tip={show(req.project)}>{doc?.name ?? basename(req.project)}</span>
        </div>
        {project?.inputs.map((i) => (
          <div key={i.role}>
            {req.inputs?.[i.role] ? "Revision on trial" : "STEP file"}
            <code>{show(req.inputs?.[i.role] ?? i.file)}</code>
          </div>
        ))}
        {ask && (
          <label className="mc-checkline">
            <input
              type="checkbox"
              checked={!!req.no_tolerance}
              onChange={(e) => {
                setRunOptions({ no_tolerance: e.target.checked });
                usePreflight.setState((s) => ({ pending: s.pending && { ...s.pending, req: Object.assign(s.pending.req, { no_tolerance: e.target.checked || undefined }) } }));
              }}
            />
            <span>
              As drawn only, without tolerances
              <small>Faster. For a project with tolerances such a result never counts as current.</small>
            </span>
          </label>
        )}
        {ask && (
          <div>
            Compared with
            <code>{req.baseline ? show(req.baseline) : "nothing"}</code>
            <div className="wf-row">
              <button onClick={() => openFileDialog({ title: "Earlier result to compare with", kinds: ["json"], multi: false, dir: dirname(req.out), onPick: (p) => (setRunOptions({ baseline: p[0] }), usePreflight.setState((s) => ({ pending: s.pending && { ...s.pending, req: Object.assign(s.pending.req, { baseline: p[0] }) } }))) })}>
                Choose an earlier result…
              </button>
              {req.baseline && <button onClick={() => (setRunOptions({ baseline: null }), usePreflight.setState((s) => ({ pending: s.pending && { ...s.pending, req: Object.assign(s.pending.req, { baseline: undefined }) } })))}>Compare with nothing</button>}
            </div>
          </div>
        )}
        <div>
          The result is written to
          <code className="wf-dest">{show(req.out)}</code>
        </div>
        <p
          className={destination.ok === false ? "wf-warn" : destination.ok ? "wf-ok" : "wf-muted"}
          role={destination.ok === false ? "alert" : "status"}
          data-testid="destination-check"
        >
          {destination.ok === false ? "Not writable · " : ""}
          {destination.text}
        </p>
      </div>
    </Dialog>
  );
}
