/** What a trial with another file is, and the one press that makes it the project's own; and, when a project is opened again, the trial that came after its newest
 * result (second cold user, 3 and 4). */
import { takeOverAndRun, useAuthoring } from "../../authoring/store";
import { activeDoc, openEvidence, shownRelation, shownStanding, useStore } from "../../store";
import { fmtVerdict } from "../../format";
import { TAKE_OVER, trialText } from "../../workflow/trial";
import { JobButton } from "../controls/JobButton";

export function useTrialText(): string | null {
  const doc = useStore(activeDoc);
  const relation = useStore((s) => JSON.stringify(shownRelation(s)));
  const standing = useStore(shownStanding);
  return doc ? trialText(JSON.parse(relation), standing, doc) : null;
}

/** The button for all of it, wherever a text speaks of the project's file. */
export function TakeOver({ size }: { size?: "sm" }) {
  const standing = useStore(shownStanding);
  const readOnly = useAuthoring((s) => !!s.doc?.read_only);
  if (standing !== "trial") return null;
  return (
    <JobButton size={size} disabledReason={readOnly ? "This project is read-only" : null} tip="The file is copied into the project, the requirements stay as they are, and the checks run on it, compared with the last result of another file" onClick={() => void takeOverAndRun()}>
      {TAKE_OVER}
    </JobButton>
  );
}

export function TrialNote() {
  const text = useTrialText();
  if (!text) return null;
  return (
    <div className="mc-note" data-testid="trial">
      <p>{text}</p>
      <TakeOver size="sm" />
    </div>
  );
}

export function LaterTrial() {
  const later = useStore((s) => (s.laterTrial && s.laterTrial.project === s.project?.path && s.laterTrial.path !== s.activeDocPath ? s.laterTrial : null));
  if (!later) return null;
  return (
    <p className="mc-note" data-testid="later-trial">
      A later file was tried: <b>{later.file}</b>, {fmtVerdict(later.verdict)} as recorded.{" "}
      <button type="button" className="mc-link-btn" onClick={() => void openEvidence(later.path)}>Show it</button>
    </p>
  );
}
