/** Two questions of the kind that a program must not answer for its user (second cold user, 2 and 3): what a STEP file is that was opened beside a project, and whether
 * a report is wanted of a trial or of the project's own file. */
import { basename } from "../../format";
import { takeOverAndRun, exportReport, useAuthoring } from "../../authoring/store";
import { checkCount } from "../../workflow/product";
import { TAKE_OVER, trialText } from "../../workflow/trial";
import { activeDoc, checkRevision, openStep, shownRelation, shownStanding, useStore } from "../../store";
import { JobButton } from "../controls/JobButton";
import { Button } from "../controls/controls";
import { Dialog } from "../controls/overlays";

export function StepChoiceDialog() {
  const paths = useStore((s) => s.stepChoice);
  const project = useStore((s) => s.project);
  if (!paths || !project) return null;
  const close = () => useStore.setState({ stepChoice: null });
  const name = paths.map(basename).join(" + "), own = project.inputs.map((i) => basename(i.file)).join(" + ");
  const why = (paths.length > 1 ? "A revision is one file" : project.inputs.length !== 1 ? "This project has several STEP files: use Check a revised STEP… for one of them" : !checkCount(project) ? "This project has no checks yet" : null);
  return (
    <Dialog
      title={`Open ${name}`}
      width={560}
      onClose={close}
      footer={
        <>
          <Button variant="ghost" onClick={close}>Cancel</Button>
          <span className="spacer" />
          <Button onClick={() => (close(), void openStep(paths, { alone: true }))}>Open it by itself</Button>
          <JobButton variant="primary" disabledReason={why} onClick={() => (close(), void checkRevision(project.inputs[0].role, paths[0]))}>Check it as a revised STEP</JobButton>
        </>
      }
    >
      <div className="mc-ask" data-testid="step-choice">
        <p>The project <b>{project.name || basename(project.path)}</b> is open, with <b>{own}</b>. Its checks and verdicts are about that file, not about {name}.</p>
        <p><b>Open it by itself:</b> the project is closed first. Its checks and results stay in its folder.</p>
        <p><b>Check it as a revised STEP:</b> the project stays open, and {name} is checked against the same requirements and compared.</p>
      </div>
    </Dialog>
  );
}

export function TrialExportDialog() {
  const open = useStore((s) => s.trialExport);
  const doc = useStore(activeDoc);
  const relation = useStore((s) => JSON.stringify(shownRelation(s)));
  const standing = useStore(shownStanding);
  const readOnly = useAuthoring((s) => !!s.doc?.read_only);
  if (!open || !doc) return null;
  const close = () => useStore.setState({ trialExport: false });
  return (
    <Dialog
      title="Report of a trial"
      width={560}
      onClose={close}
      footer={
        <>
          <Button variant="ghost" onClick={close}>Cancel</Button>
          <span className="spacer" />
          <JobButton onClick={() => (close(), void exportReport(true))}>Export the trial as it is</JobButton>
          <JobButton variant="primary" disabledReason={readOnly ? "This project is read-only" : null} onClick={() => (close(), void takeOverAndRun())}>{TAKE_OVER}</JobButton>
        </>
      }
    >
      <div className="mc-ask" data-testid="trial-export">
        <p>{trialText(JSON.parse(relation), standing, doc)}</p>
        <p>The report of the trial has the verdicts and the measured gaps, and says that it is a trial. For a report with guaranteed values make the file the project's own; the checks run again, and then you export.</p>
      </div>
    </Dialog>
  );
}
