/** The panel below the view: the movement with its gap plot, the comparison of two revisions, or (from the menus) jobs and log. One title line; a
 * choice between movement and comparison only when both are there. */
import { X } from "lucide-react";
import { comparisonDoc, setDockTab, setLayout, useStore } from "../../store";
import { common } from "../../workflow/compared";
import { IconButton, SegmentedControl } from "../controls/controls";
import { MotionDock, MotionHeader } from "./MotionDock";
import { CompareActions, CompareDock } from "./CompareDock";
import { JobsDock } from "./JobsDock";
import { LogDock } from "./LogDock";

export function Dock() {
  const tab = useStore((s) => s.dockTab);
  const hasCmp = useStore((s) => !!comparisonDoc(s));
  const revisions = useStore((s) => { const c = comparisonDoc(s)?.comparison; return !!c && common(c).comparable; });
  const hasMotion = useStore((s) => !!s.activeMotionId);
  const title = { motion: "Movement", compare: revisions ? "Comparison of two revisions" : "Comparison of two results", jobs: "Jobs", log: "Log" }[tab];
  return (
    <div className="mc-dock__inner">
      <div className="mc-dock__bar">
        {hasCmp && hasMotion && (tab === "motion" || tab === "compare") ? (
          <SegmentedControl ariaLabel="Panel" size="sm" value={tab} onChange={(t) => setDockTab(t)} options={[{ value: "motion", label: "Movement" }, { value: "compare", label: "Comparison" }]} />
        ) : (
          tab !== "motion" && <h2>{title}</h2>
        )}
        {tab === "motion" && <MotionHeader />}
        {tab === "compare" && <CompareActions />}
        {(tab === "jobs" || tab === "log") && <span className="spacer" />}
        <IconButton icon={X} size="sm" label="Close this panel" kbd="P" onClick={() => setLayout({ dockCollapsed: true })} />
      </div>
      <div className="mc-dock__body" role="region" aria-label={title}>
        {tab === "motion" && <MotionDock />}
        {tab === "compare" && <CompareDock />}
        {tab === "jobs" && <JobsDock />}
        {tab === "log" && <LogDock />}
      </div>
    </div>
  );
}
