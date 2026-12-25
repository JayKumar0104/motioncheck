/** The one bar at the top: product, menus, the document with its save state, what is known about it, and the one main action. */
import { useEffect, useRef, useState } from "react";
import { Boxes, ChevronDown, CircleDashed, CircleStop, Play } from "lucide-react";
import { PreviousFailure } from "../workflow/History";
import { activeDoc, cancelJob, closeDoc, docBinding, selectJob, setActiveDoc, setDockTab, setRightTab, showItsModel, shownRelation, shownStanding, useStore, viewFits } from "../../store";
import { basename, dirname, fmtVerdict } from "../../format";
import { designName } from "../../store/logic";
import { otherRun, ownRun, runName, unfinishedOthers } from "../../store/runs";
import { ranAt, trialText, requirementsOf } from "../../workflow/trial";
import { badgeBinding, checkCount, freshness, homePath, liveWording, projectName, useNow } from "../../workflow/product";
import { label } from "../../workflow/logic";
import { useAuthoring } from "../../authoring/store";
import { setWorkspace, useStacks } from "../../stacks/store";
import { Button, cx, Spinner, VerdictBadge } from "../controls/controls";
import { Popover } from "../controls/overlays";
import { useRecorded } from "../lib/recorded";
import { command } from "./actions";
import { useCommand } from "./useCommand";
import { MenuBar } from "./MenuBar";

function Mark() {
  return (
    <div className="mc-mark" aria-label="MotionCheck Workbench">
      <svg width="20" height="20" viewBox="0 0 16 16" aria-hidden>
        <rect width="16" height="16" rx="3" fill="var(--c-surface3)" />
        <path d="M3 11.5 6.5 4l3 5 1.5-2.5L13 11.5" stroke="var(--c-accent)" strokeWidth="1.6" fill="none" strokeLinejoin="round" />
      </svg>
      <span className="mc-mark__text">MotionCheck</span>
    </div>
  );
}

/** What is open, whether it is saved, and where it is. */
function DocumentName() {
  const model = useStore((s) => s.model);
  const loading = useStore((s) => s.modelLoading);
  const project = useStore((s) => s.project);
  const doc = useStore(activeDoc);
  const override = useStore((s) => Object.values(s.runOptions.inputs)[0]);
  const editDirty = useAuthoring((s) => !!s.editor?.dirty);
  const stackDirty = useStacks((s) => s.dirty);
  const ownSha = useAuthoring((s) => (s.doc?.path === project?.path ? s.doc?.sha256 : null));
  const readOnly = useAuthoring((s) => s.doc?.path === project?.path && !!s.doc?.read_only);
  if (!project && !model) return loading ? <span className="mc-docname muted">Opening {loading}…</span> : null;
  const files = model?.files ?? [];
  const name = project ? projectName(project) : files.map(basename).join(" + ");
  const state = editDirty || stackDirty ? "unsaved changes" : readOnly ? "read-only" : project ? "saved" : "STEP file, no project";
  // a verdict stands under the file it is about: with a result open that file is named here, whatever the project is called
  const design = project && doc && doc.findings.length ? designName(doc) : null;
  const whose = design && doc ? requirementsOf(doc, project && { path: project.path, sha256: ownSha }) : null; // the file and the project beside it belong together
  const of = whose?.other ? `project ${whose.name ?? "not named"}, not the open one` : `project ${name}`;
  const inView = files.map(basename).join(" + ");
  const shown = project && model && (!project.inputs.some((i) => files.includes(i.file)) || (design && design !== inView)) ? inView : null;
  const tip = [
    project ? `Project: ${homePath(project.path)}` : `Model: ${files.map(homePath).join(", ")}`,
    project ? `STEP file: ${project.inputs.map((i) => homePath(i.file)).join(", ")}` : "Create a project to add checks",
    shown ? `In the view: ${shown}${override ? " (a revision; the project keeps its own file)" : ""}` : "",
    editDirty ? "A check is not saved (Save, or Cancel in the inspector)" : stackDirty ? "A tolerance stack is not saved" : "",
  ];
  return (
    <button type="button" className="mc-docname" onClick={() => setRightTab(project ? "project" : "guide")} data-tip={tip.filter(Boolean).join("\n")} aria-label={`${design ? `${design}, ${of}` : name}, ${state}`}>
      {design && <span className="mc-docname__design ellipsis" data-testid="design-name">{design}</span>}
      <span className={cx("mc-docname__name ellipsis", design && "is-project")}>{design ? of : name}</span>
      <span
        className={cx("mc-docname__state", (editDirty || stackDirty) && "is-dirty")}
        data-testid={editDirty || stackDirty ? "unsaved-chip" : undefined}
        role={editDirty || stackDirty ? "status" : undefined}
      >
        {loading ? "opening…" : shown && shown !== design ? `${state}, showing ${shown}` : state}
      </span>
    </button>
  );
}

/** One chip for what is known: the verdict of the open result and whether it still counts. Everything behind it is one click away. */
function StateChip() {
  const model = useStore((s) => s.model);
  const project = useStore((s) => s.project);
  const docs = useStore((s) => s.docs);
  const doc = useStore(activeDoc);
  const info = useStore((s) => (doc ? s.stale[doc.source.path] : undefined));
  const connection = useStore((s) => s.connection);
  const geometryOk = useStore((s) => docBinding(s).ok);
  const fits = useStore(viewFits), standing = useStore(shownStanding);
  const job = useStore(ownRun);
  const recorded = useRecorded(); // Phase 17 (P8): not confirmed current: neutral, "as recorded"
  const now = useNow(2000);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  const shownPath = doc?.source.path, asked = !!job;
  useEffect(() => setOpen(false), [shownPath, asked]); // it was opened for that result, not for the next one
  if (job && connection !== "ok")
    return (
      <button type="button" className="mc-state is-quiet" onClick={() => setRightTab("guide")} role="status" data-testid="state-chip" data-tip="The Workbench server does not answer, so nothing is known about the run">
        <CircleDashed size={14} aria-hidden /> No answer from the run
      </button>
    );
  if (job)
    return (
      <button type="button" className="mc-state" onClick={() => setRightTab("guide")} role="status" data-testid="state-chip">
        <Spinner size={13} /> Checking, {Math.floor(job.elapsed_s ?? 0)} s
      </button>
    );
  const list = (
    <>
      <h3 className="label">Open results</h3>
      <ul className="mc-statepop__list">
        {docs.map((d) => (
          <li key={d.source.path} className={cx(d === doc && "is-on")}>
            <button type="button" onClick={() => (setOpen(false), void setActiveDoc(d.source.path))} data-tip={homePath(d.source.path)}>
              <span className="ellipsis">{designName(d)}</span>
              <small>
                {fmtVerdict(String(d.verdict?.overall ?? ""))}{ranAt(d) ? `, ${ranAt(d)}` : ""}
              </small>
            </button>
            <button type="button" className="mc-link-btn" onClick={() => closeDoc(d.source.path)} aria-label={`Close the result of ${designName(d)}`}>
              Close
            </button>
          </li>
        ))}
      </ul>
    </>
  );
  // a verdict never stands beside a model that it was not made for (second cold user, 3)
  if (doc && !fits)
    return (
      <button type="button" className="mc-state is-quiet" data-testid="foreign-model" onClick={showItsModel} data-tip="The model in the view is another one. Click to show the model of this result">
        <Boxes size={14} aria-hidden /> The result is of {designName(doc)}. Show it
      </button>
    );
  if (!doc && docs.length)
    return (
      <>
        <button ref={ref} type="button" className="mc-state is-quiet" data-testid="state-chip" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}>
          No result of this file <ChevronDown size={13} aria-hidden />
        </button>
        {open && <Popover anchor={ref} onClose={() => setOpen(false)} align="end" ariaLabel="Open results" className="mc-statepop">{list}</Popover>}
      </>
    );
  if (!doc)
    return checkCount(project) ? (
      <span className="mc-state is-quiet" data-testid="state-chip" data-tip="No result of this project is open">
        <CircleDashed size={14} aria-hidden /> Not checked yet
      </span>
    ) : null;
  const status = info?.assessment?.status;
  // the verdict and the word beside it change in the same moment: "as recorded" never stands beside "current" (seen with a server that had stopped answering)
  const live = recorded && status === "current" ? "unconfirmed" : freshness(status, info?.checkedAt, now, info?.checkedSteady);
  const dated = liveWording(status, info?.checkedAt, info?.verifiedAt, connection, now, info?.checkedSteady);
  const both = badgeBinding(model, geometryOk, { path: doc.source.path, project: doc.project?.name ?? null });
  const word = connection !== "ok" ? "not re-verified" : live === "unconfirmed" ? "unconfirmed" : status === "current" ? "current" : standing === "trial" ? "trial" : standing === "taken" ? "run again" : label(info?.assessment);
  const trial = trialText(shownRelation(useStore.getState()), standing, doc);
  const v = doc.verdict;
  // PASS and FAIL are words for the checks as they are stated; as drawn and with tolerances are halves of them
  const extra = ([["nominal", v.tolerance == null ? null : v.nominal], ["tolerance", v.tolerance], ["procedures", v.procedures]] as const).filter(([, x]) => x != null);
  return (
    <>
      <button
        ref={ref}
        type="button"
        className={cx("mc-state", recorded && "is-recorded")}
        aria-haspopup="dialog"
        aria-expanded={open}
        data-testid="claim-chip"
        data-live={dated ?? undefined}
        data-tip={[dated ?? "", ...(trial ? [trial] : (info?.reasons ?? []))].filter(Boolean).join("\n") || undefined}
        aria-label={`Result ${fmtVerdict(String(v.overall))}${recorded ? ", as recorded" : ""}, ${word}${both ? ", the view shows other geometry" : ""}`}
        onClick={() => setOpen(!open)}
      >
        <VerdictBadge verdict={String(v.overall)} size="md" recorded={recorded} />
        <span className="mc-state__word">{word}</span>
        {both && <Boxes size={14} className="mc-text-warn" aria-hidden />}
        <ChevronDown size={13} aria-hidden />
      </button>
      {open && (
        <Popover anchor={ref} onClose={() => setOpen(false)} align="end" ariaLabel="About this result" className="mc-statepop">
          <p>
            <b>{fmtVerdict(String(v.overall))}</b> for {designName(doc)}{doc.project?.name ? `, project ${doc.project.name}` : ""}
            {recorded ? ", as recorded" : ""}. {dated ? dated[0].toUpperCase() + dated.slice(1) + "." : ""}
          </p>
          {trial ? <p className="muted">{trial}</p> : (info?.reasons ?? []).map((r, i) => (
            <p key={i} className="muted">{r}</p>
          ))}
          {both && (
            <p className="mc-text-warn" data-testid="badge-viewing">
              {both.viewing}: other geometry than this result's. Select a finding to show its own.
            </p>
          )}
          {extra.length > 0 && (
            <dl className="mc-kv">
              {extra.map(([k, x]) => (
                <span key={k} style={{ display: "contents" }}>
                  <dt>{k === "nominal" ? "as drawn" : k === "tolerance" ? "with tolerances" : k}</dt>
                  <dd>{k === "procedures" ? <VerdictBadge verdict={String(x)} size="xs" recorded={recorded} /> : x === "PASS" ? "every limit is met" : x === "FAIL" ? "not every limit is met" : "not settled"}</dd>
                </span>
              ))}
            </dl>
          )}
          {list}
          <p className="faint small ellipsis">{homePath(dirname(doc.source.path))}</p>
        </Popover>
      )}
    </>
  );
}

/** Phase 19 (B4): a check of a project that is not open. It is named, and it is not this bar's to cancel: its log is one click away, and there it says whose run it is. */
function OtherRun() {
  const job = useStore(otherRun);
  const more = useStore(unfinishedOthers) - 1;
  const answers = useStore((s) => s.connection === "ok");
  if (!job || !answers) return null;
  const name = runName(job) ?? "Another project";
  return (
    <button type="button" className="mc-state is-quiet mc-otherrun" data-testid="other-run" role="status" onClick={() => (selectJob(job.id), setDockTab("jobs"))} data-tip={`${name} is not the open project. Click for its log. It can be cancelled there`}>
      <Spinner size={13} /> <span className="ellipsis">{more > 0 ? `${name} and ${more} more are being checked` : `${name} is being checked`}</span>
    </button>
  );
}

function RunButton() {
  const run = useCommand("run-check");
  const job = useStore(ownRun);
  const primary = useStore((s) => {
    const d = activeDoc(s);
    return !d || s.stale[d.source.path]?.assessment?.status !== "current";
  });
  const answers = useStore((s) => s.connection === "ok");
  if (job && answers)
    return (
      <Button icon={CircleStop} onClick={() => void cancelJob(job.id)} disabledReason={job.cancellable === false ? "The result is being written" : null} tip="Stop the checker. No verdict comes of it">
        Cancel check
      </Button>
    );
  return (
    <Button icon={Play} variant={primary ? "primary" : "default"} {...run} kbd={command("run-check").kbd} tip="Check every requirement of this project">
      Run checks
    </Button>
  );
}

export function TopBar() {
  const workspace = useStacks((s) => s.workspace);
  const open = useStore((s) => !!(s.project || s.model || s.modelLoading || s.docs.length));
  return (
    <header className="mc-topbar">
      <Mark />
      <MenuBar />
      <DocumentName />
      <div className="spacer" />
      {workspace === "stacks" ? (
        <Button onClick={() => setWorkspace("model")}>Back to the model</Button>
      ) : open ? (
        <>
          <PreviousFailure />
          <OtherRun />
          <StateChip />
          <RunButton />
        </>
      ) : null}
    </header>
  );
}
