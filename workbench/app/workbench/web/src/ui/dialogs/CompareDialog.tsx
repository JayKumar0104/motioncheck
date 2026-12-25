/** Compare two results: runs `motioncheck compare` as a job; the comparison JSON then opens in the Compare dock. */
import { useState } from "react";
import { ArrowRight, GitCompareArrows } from "lucide-react";
import { openFileDialog, runCompare, setCompareDialogOpen, useStore } from "../../store";
import { JobButton } from "../controls/JobButton";
import { basename, fmtVerdict } from "../../format";
import { Button } from "../controls/controls";
import { Dialog } from "../controls/overlays";
import { comparableDocs, comparablePair } from "./compareLogic";

export function CompareDialog() {
  const open = useStore((s) => s.compareDialogOpen);
  if (!open) return null;
  return <CompareDialogBody />;
}

function CompareDialogBody() {
  const docs = useStore((s) => s.docs);
  const stale = useStore(s => s.stale);
  const pair = comparablePair(docs);
  const [before, setBefore] = useState<string>(pair?.[0].source.path ?? "");
  const [after, setAfter] = useState<string>(pair?.[1].source.path ?? "");
  const options = comparableDocs(docs);
  const close = () => setCompareDialogOpen(false);
  const pick = (set: (p: string) => void, title: string) =>
    openFileDialog({
      title,
      kinds: ["json"],
      multi: false,
      confirmLabel: "Use this result",
      onPick: (p) => p[0] && set(p[0]),
    });

  const reason =
    !before || !after ? "Choose both results" : before === after ? "Before and after must be different results" : null;

  const side = (label: string, value: string, set: (p: string) => void) => (
    <div className="mc-cmpdlg__side">
      <div className="label">{label}</div>
      <select className="mc-input" value={value} aria-label={`${label} result`} onChange={(e) => set(e.target.value)}>
        <option value="">choose an open result…</option>
        {options.map((d) => (
          <option key={d.source.path} value={d.source.path}>
            {basename(d.source.path)} · {stale[d.source.path]?.assessment?.status.replaceAll("_", " ") ?? "pending"} · {fmtVerdict(String(d.verdict.overall))}
          </option>
        ))}
        {value && !options.some((d) => d.source.path === value) && <option value={value}>{basename(value)}</option>}
      </select>
      <button type="button" className="mc-link-btn" onClick={() => pick(set, `Choose the ${label} result`)}>
        browse…
      </button>
      {value && (
        <div className="mono faint small ellipsis" data-tip={value}>
          {value}
        </div>
      )}
    </div>
  );

  return (
    <Dialog
      title={
        <span className="row">
          <GitCompareArrows size={14} strokeWidth={1.75} aria-hidden /> Compare results
        </span>
      }
      onClose={close}
      width={620}
      footer={
        <>
          <span className="faint small grow">
            Runs bin/motioncheck compare. The two results are compared as recorded; no repair is confirmed.
          </span>
          <Button variant="ghost" onClick={close}>
            Cancel
          </Button>
          <JobButton
            variant="primary"
            icon={GitCompareArrows}
            disabledReason={reason}
            onClick={() => void runCompare(before, after)}
          >
            Compare
          </JobButton>
        </>
      }
    >
      <div className="mc-cmpdlg">
        {side("before", before, setBefore)}
        <ArrowRight size={16} strokeWidth={1.5} className="faint" aria-hidden />
        {side("after", after, setAfter)}
      </div>
    </Dialog>
  );
}
