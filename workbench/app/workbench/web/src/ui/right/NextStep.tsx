/** Nothing is selected: what is open, what is known, and the one thing to do next. Every state has its own words: nothing checked yet, running,
 * finished, cancelled, failed, out of date, server gone. */
import { useEffect, useRef } from "react";
import { ArrowRight, CircleStop, FilePlus2, FileText, FolderOpen, Play, Ruler, ScanLine } from "lucide-react";
import type { Job } from "../../contract";
import { activeDoc, cancelJob, openDialog, selectFinding, setDockTab, setRightTab, shownStanding, toggleMeasureMode, useStore } from "../../store";
import { requirementsOf } from "../../workflow/trial";
import { startNew, useAuthoring } from "../../authoring/store";
import { FORMS, NEW_FORMS } from "../../authoring/forms";
import { designName, findingLabel, isOptional, isSetup, tally, verdictRank } from "../../store/logic";
import { leftOutIn } from "../../workflow/coverage";
import { useResultNames } from "../lib/names";
import { basename, plural, fmtVerdict } from "../../format";
import { label, progressText } from "../../workflow/logic";
import { stageText } from "../../workflow/journey";
import { checkCount, homeText, leftOutNote, projectName } from "../../workflow/product";
import { openNewProjectDialog } from "../authoring/NewProjectDialog";
import { Button, VerdictBadge } from "../controls/controls";
import { CHECK_ICON, CHECK_QUESTION } from "../lib/checks";
import { useRecorded } from "../lib/recorded";
import { useCommand } from "../shell/useCommand";
import { useCheckRows } from "../left/Browser";
import { LaterTrial, TrialNote, useTrialText } from "./TrialNote";

export function NextStep() {
  const model = useStore((s) => s.model);
  const loading = useStore((s) => s.modelLoading);
  const project = useStore((s) => s.project);
  const doc = useStore(activeDoc);
  const own = useAuthoring((s) => (s.doc && s.doc.path === project?.path ? s.doc : null));
  const job = useStore((s) => s.jobs.find((j) => j.request?.kind === "project_check" && j.request.project === s.project?.path));
  const refused = useStore((s) => (s.checkError && s.checkError.project === s.project?.path ? s.checkError.message : null));
  const run = useCommand("run-check"), scan = useCommand("tool-autoscan"), measure = useCommand("measure"), add = useCommand("add-clearance");
  const running = job?.state === "running" || job?.state === "queued";
  const n = own?.checks.length ?? checkCount(project);
  const ref = useRef<HTMLDivElement>(null);
  // the start panel is gone once something is open; the keyboard goes on to the next step, not to nowhere
  const at = [model?.info.model_id, project?.path, running, doc?.source.path].join("|");
  useEffect(() => {
    if (document.activeElement === document.body) ref.current?.querySelector<HTMLElement>(".mc-btn--primary:not([aria-disabled]), [data-focus]")?.focus({ preventScroll: true });
  }, [at]);
  let body: React.ReactNode;
  if (running) body = <Running job={job} />;
  else if (!project && !doc)
    body = !model ? (
      <>
        <h3>{loading ? `Reading ${loading}` : "Open a STEP file"}</h3>
        <p>{loading ? "The bodies are read from the file, then drawn. A large assembly can take a while." : "Start with your own export, or with a sample."}</p>
        {loading ? <progress aria-label="Reading the STEP file" /> : <Button icon={FolderOpen} variant="primary" onClick={() => openDialog("step")}>Open STEP…</Button>}
      </>
    ) : (
      <>
        <h3>What do you want to know?</h3>
        <p>To check how much room parts have, make a project from this STEP file. It keeps a copy of the file, your checks and their results together.</p>
        <Button icon={FilePlus2} variant="primary" onClick={() => openNewProjectDialog(model.files)}>Create a project…</Button>
        <Button icon={ScanLine} {...scan}>Find possible problems</Button>
        <Button icon={Ruler} disabledReason={measure.disabledReason} onClick={() => toggleMeasureMode(true)}>Measure a distance</Button>
      </>
    );
  else if (project && !n)
    body = (
      <>
        <h3>Add the first check</h3>
        <p>Which question do you have about this design?</p>
        <ul className="mc-questions">
          {NEW_FORMS.map((f) => {
            const I = CHECK_ICON[f];
            return (
              <li key={f}>
                <button type="button" aria-disabled={add.disabledReason ? true : undefined} data-tip={add.disabledReason ?? undefined} onClick={() => !add.disabledReason && startNew(f)}>
                  <I size={16} strokeWidth={1.75} aria-hidden />
                  <span>
                    {CHECK_QUESTION[f]}
                    <small>{FORMS[f].title}</small>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <p>Not sure where to look?</p>
        <Button icon={ScanLine} {...scan}>Find possible problems</Button>
      </>
    );
  else if (!doc)
    body = (
      <>
        <h3>{plural(n, "check")} ready to run</h3>
        <p>The checker works out how much room there is and compares it with what you asked for.</p>
        <Button icon={Play} variant="primary" {...run}>
          Run {plural(n, "check")}
        </Button>
        <Button icon={ScanLine} {...scan}>Find possible problems</Button>
      </>
    );
  else body = <Outcome />;
  return (
    <div className="mc-next" ref={ref}>
      {!running && refused && <p className="mc-note mc-note--bad" role="alert">The checks did not start. {homeText(refused)}</p>}
      {!running && !refused && job?.state === "cancelled" && <p className="mc-note" role="status">The last run was cancelled. It gave no verdict, and nothing was written.</p>}
      {!running && !refused && job?.verdict === "ERROR" && (
        <div className="mc-note mc-note--bad" role="alert">
          <p>The last run stopped with an error, so there is no verdict. {homeText((job.error_reason ?? "").replace(/^[a-z]/, (c) => c.toUpperCase()))}</p>
          <button type="button" className="mc-link-btn" onClick={() => setDockTab("jobs")}>Open its log</button>
        </div>
      )}
      {body}
    </div>
  );
}

function Running({ job }: { job: Job }) {
  const answers = useStore((s) => s.connection === "ok");
  if (!answers)
    return (
      <>
        <h3>No answer from the run</h3>
        <p role="status">The Workbench server does not answer, so nothing is known about this run. If the server ended, the run ended with it. This page says so as soon as a server is there again.</p>
      </>
    );
  return (
    <>
      <h3>Checking</h3>
      <progress aria-label="Checking the project" />
      <p role="status" tabIndex={-1} data-focus data-tip={homeText(job.progress)}>
        {stageText(job.progress) || progressText(job.progress) || (job.state === "queued" ? "Waiting for another run" : "Working")}, {Math.floor(job.elapsed_s ?? 0)} s
      </p>
      <p className="muted">Every check runs twice. The second run proves the distances between curved parts. You can go on looking at the model.</p>
      <Button icon={CircleStop} onClick={() => void cancelJob(job.id)} disabledReason={job.cancellable === false ? "The result is being written" : null}>Cancel check</Button>
      <button type="button" className="mc-link-btn" onClick={() => setDockTab("jobs")}>Show the log</button>
    </>
  );
}

/** What the open result says, in one line per check. */
function Outcome() {
  const doc = useStore(activeDoc)!;
  const project = useStore((s) => s.project);
  const own = useAuthoring((s) => (s.doc && s.doc.path === project?.path ? s.doc : null));
  const info = useStore((s) => s.stale[doc.source.path]);
  const connection = useStore((s) => s.connection);
  const recorded = useRecorded();
  const trial = useTrialText(), standing = useStore(shownStanding);
  const run = useCommand("run-check"), revise = useCommand("revise"), report = useCommand("export-report");
  const { rows } = useCheckRows(own), nameOf = useResultNames();
  const holds = (project?.inputs ?? []).map((i) => basename(i.file)).join(" + ");
  const other = holds && holds !== designName(doc) ? holds : null;
  const all = rows.filter((r) => r.finding && r.kind !== "procedure" && !r.half && !isSetup(r.finding)).sort((a, b) => Number(isOptional(a.finding!)) - Number(isOptional(b.finding!)) || verdictRank(a.finding!.verdict) - verdictRank(b.finding!.verdict));
  const sum = tally(all.map((r) => r.finding!), doc.verdict.overall), none = doc.findings.some(isSetup), whose = requirementsOf(doc, project && { path: project.path, sha256: own?.sha256 });
  const without = leftOutIn(all.map((r) => r.finding!), findingLabel, nameOf);
  const state = info?.assessment?.status;
  return (
    <>
      <h3>
        {sum.head ?? (none ? "This result holds no check" : `${designName(doc)}: ${fmtVerdict(String(doc.verdict.overall))}${recorded ? ", as recorded" : ""}`)}
        {recorded && all.length ? (trial ? ", in a trial" : ", as recorded") : ""}
      </h3>
      <LaterTrial />
      {connection === "ok" && trial ? <TrialNote /> : <p className="muted">
        {connection !== "ok"
          ? "The server is not answering, so nothing here is confirmed."
          : !recorded
            ? `The files have not changed since this run${info?.checkedAt ? `; last looked at ${new Date(info.checkedAt).toLocaleTimeString("en-GB")}` : ""}.`
            : state === "current" || state === "pending" || !state
              ? "Waiting for the server to confirm this result."
              : `${label(info?.assessment)}: ${homeText(info?.reasons.join("; ") ?? "")}. ${other ? `The project holds ${other} now, so running the checks again would check that file, not this one.` : "Run the checks again for a verdict that counts now."}`}
      </p>}
      <p className="muted" data-testid="design">Checked was {designName(doc)}, {whose.name ? `with the requirements of project ${whose.name}` : "and the result names no project"}{whose.moved ? ", when its project file was in another place" : ""}{whose.other && whose.name ? `. That is another project file than the open one, ${projectName(project!)}` : ""}.</p>
      {leftOutNote(project?.path) && <p className="mc-note">{leftOutNote(project?.path)}</p>}
      {sum.beside && <p className="muted" data-testid="not-required">{sum.beside}</p>}
      {sum.passed && <p className="mc-note" data-testid="covers">This covers {sum.asked.length === 1 ? "this one check" : `these ${sum.asked.length} checks`} and nothing else.{without && <> <b data-testid="covers-not">{without}</b></>} It is no approval to build or use the part.</p>}
      <ul className="mc-outcome">
        {all.map((r) => (
          <li key={r.key}>
            <button type="button" onClick={() => (setRightTab("findings"), selectFinding(r.finding!.id))}>
              <VerdictBadge verdict={r.finding!.verdict} size="xs" short recorded={recorded} />
              <span className="ellipsis">{r.label}{isOptional(r.finding!) ? ", not required" : ""}</span>
              <ArrowRight size={14} aria-hidden />
            </button>
          </li>
        ))}
      </ul>
      {project && (
        <>
          {standing !== "trial" && <Button icon={Play} variant={recorded && state !== "pending" ? "primary" : "default"} {...run}>Run checks again</Button>}
          <Button icon={FilePlus2} {...revise}>Check a revised STEP…</Button>
          <Button icon={FileText} {...report}>Export report…</Button>
        </>
      )}
      <button type="button" className="mc-link-btn" onClick={() => setRightTab("findings")}>Everything this result lists</button>
    </>
  );
}
