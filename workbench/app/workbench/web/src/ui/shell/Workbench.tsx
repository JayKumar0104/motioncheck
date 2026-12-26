/** Application frame (DESIGN "Layout"): top bar, left panel, viewport, right panel, bottom dock, status bar. */
import { useEffect, useRef, useState } from "react";
import { activeDoc, comparisonDoc, DEFAULT_LAYOUT, dismissEndedRun, initApp, openEvidence, refreshHealth, refreshStale, setLayout, setLeaveGuard, setRightTab, useStore } from "../../store";
import { ResizeHandle, TooltipLayer } from "../controls/overlays";
import { Preflight } from "../workflow/Check";
import { TopBar } from "./TopBar";
import { useCommand } from "./useCommand";
import { projectWord } from "../../store/runs";
import { JobButton } from "../controls/JobButton";
import { StatusBar } from "./StatusBar";
import { Shortcuts } from "./Shortcuts";
import { HelpDialogs } from "./HelpDialogs";
import { Toasts } from "./Toasts";
import { useGlobalKeys } from "./keyboard";
import { useShownGap } from "../lib/shownGap";
import { CommandPalette } from "./CommandPalette";
import { Browser } from "../left/Browser";
import { RightPanel } from "../right/RightPanel";
import { Viewport } from "../viewport/Viewport";
import { Dock } from "../dock/Dock";
import { FileDialog } from "../dialogs/FileDialog";
import { CompareDialog } from "../dialogs/CompareDialog";
import { StepChoiceDialog, TrialExportDialog } from "../dialogs/TrialDialogs";
import { ViewerContextMenu } from "../viewport/ContextMenu";
import { ErrorBoundary } from "./ErrorBoundary";
import { NewProjectDialog } from "../authoring/NewProjectDialog";
import { StacksWorkspace } from "../stacks/StacksWorkspace";
import { refreshFromDisk, useStacks } from "../../stacks/store";
import { cancelEdit, followFile, useAuthoring } from "../../authoring/store";
import { viewerOnlyReason } from "../../workflow/viewerOnly";
import { change, useFlow } from "../../workflow/modules";
import { SegmentedControl } from "../controls/controls";

/** Phase 15: the server's answer is visible. While it does not answer, results read "not re-verified"; a restarted
 * server reloads the page and reopens the same files (judged again by the new server). */
function ConnectionBanner() {
  const c = useStore((s) => s.connection);
  if (c === "ok") return null;
  return (
    <div className={"mc-conn mc-conn--" + c} role="alert" data-testid="connection-banner">
      {c === "lost" ? (
        <>
          <b>The Workbench server is not answering.</b> Results are shown as recorded and nothing counts as proven until it is back. If you closed its window, start MotionCheck Workbench again: this page
          reconnects by itself. <button onClick={() => void refreshHealth()}>Try now</button>
        </>
      ) : (
        <>
          <b>The server was started again.</b> Opening the same files; every result is judged again.
        </>
      )}
    </div>
  );
}

/** Phase 19 (B10): the server ended while it was checking this project. Its run has no end and no verdict; what was known before stands. Or the run had finished and
 * this page did not hear of it: its result is offered. Said until it is put away or the checks are run again, since the page loads again when the server is back and
 * nobody may have been looking. */
export function EndedRunNote() {
  const last = useStore((s) => s.endedRuns.find((r) => r.project === s.project?.path));
  const earlier = useStore((s) => { const d = activeDoc(s); return !!last && d?.project?.file === last.project; });
  const onScreen = useStore((s) => !!last?.result && s.activeDocPath === last.result);
  const run = useCommand("run-check");
  if (!last) return null;
  const result = last.end === "finished" ? last.result : null;
  if (result)
    return onScreen ? null : (
      <div className="mc-conn mc-conn--viewer-only mc-conn--run" role="status" data-testid="finished-run">
        <b>The last run of {projectWord(last.project)} finished just before the Workbench server ended.</b> Its result is not the one on the screen.
        <button type="button" onClick={() => void openEvidence(result).then((doc) => { if (doc) dismissEndedRun(last.project); })}>Open result</button>
        <button type="button" onClick={() => dismissEndedRun(last.project)}>Close</button>
      </div>
    );
  return (
    <div className="mc-conn mc-conn--viewer-only mc-conn--run" role="status" data-testid="lost-run">
      <b>The last run of {projectWord(last.project)} was lost.</b> The Workbench server ended while it was checking, so there is no verdict of it.
      {earlier ? " The result shown is an earlier one and stands as before." : ""}
      <JobButton size="sm" disabledReason={run.disabledReason} onClick={run.onClick}>Run checks</JobButton>
      <button type="button" onClick={() => dismissEndedRun(last.project)}>Close</button>
    </div>
  );
}

/** Phase 16 (W3): a server without a qualified result channel runs viewer-only; say so, with its reason. A row of its own
 * under the top bar (Phase 17: floating above the status bar, it covered the clearance plot whenever the dock was open);
 * over the Stacks workspace, which has no dock, it floats as before. */
function ViewerOnlyBanner({ over }: { over: boolean }) {
  const reason = useStore((s) => viewerOnlyReason(s.health));
  if (!reason) return null;
  return (
    <div className={"mc-conn mc-conn--viewer-only" + (over ? " is-over" : "")} role="alert" data-testid="viewer-only-banner">
      <b>Viewer-only.</b> Running checks, comparisons, current-status claims and report export are disabled: {reason}.
      Opening, inspecting and measuring still work.
    </div>
  );
}

function useWindowSize() {
  const [size, setSize] = useState(() => ({ w: window.innerWidth, h: window.innerHeight }));
  useEffect(() => {
    const on = () => setSize({ w: window.innerWidth, h: window.innerHeight });
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return size;
}

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function Workbench() {
  const layout = useStore((s) => s.layout);
  const workspace = useStacks((s) => s.workspace);
  const { w, h } = useWindowSize();
  useGlobalKeys();
  useShownGap();
  useEffect(() => initApp(), []);
  // Phase 15: leaving a project, example or model with an unsaved requirement edit asks first; confirming discards it
  useEffect(() => {
    setLeaveGuard((what) => {
      const { editor: ed, groupTyped } = useAuthoring.getState();
      const stack = useStacks.getState().dirty;
      const typed = ed?.dirty && !ed.saving; // a save that is under way goes through: there is nothing to discard, and it says how it ended
      if (!typed && !groupTyped && !stack) return true;
      const which = [typed && "a requirement edit", groupTyped && "a group", stack && "a stack draft"].filter(Boolean).join(" and ");
      if (!window.confirm(`Unsaved changes: ${which}.\n${what} and discard them?`)) return false;
      if (typed) cancelEdit();
      return true;
    });
    return () => setLeaveGuard(() => true);
  }, []);
  // phase 13: unsaved edits (a requirement form or a stack draft) are protected from an accidental reload or close
  useEffect(() => {
    const onBefore = (e: BeforeUnloadEvent) => {
      const { editor: ed, groupTyped } = useAuthoring.getState();
      if (ed?.dirty || groupTyped || useStacks.getState().dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", onBefore);
    return () => window.removeEventListener("beforeunload", onBefore);
  }, []);
  // I3: a file edited outside the Workbench makes its results stale; re-check when the window regains focus
  useEffect(() => {
    window.addEventListener("focus", refreshStale);
    window.addEventListener("focus", refreshFromDisk);
    const follow = () => void followFile();
    window.addEventListener("focus", follow);
    const turn = setInterval(() => useAuthoring.getState().editor && !document.hidden && follow(), 2000);
    return () => {
      window.removeEventListener("focus", refreshStale);
      window.removeEventListener("focus", refreshFromDisk);
      window.removeEventListener("focus", follow);
      clearInterval(turn);
    };
  }, []);

  // Phase 18: when everything is closed the Guide is at its beginning again, not at the last step of the closed project
  const nothingOpen = useStore((s) => !s.model && !s.modelLoading && !s.project && !s.projectLoading && !s.docs.length && !s.docLoading);
  useEffect(() => {
    if (!nothingOpen) return;
    change({ module: "autoscan", step: 0, wanted: undefined });
    setRightTab("guide");
  }, [nothingOpen]);

  // The model is the main thing: the panels give way first, and what has nothing to show is not there at all
  const hasDock = useStore((s) => !s.layout.dockCollapsed && (s.dockTab === "jobs" || s.dockTab === "log" || (s.dockTab === "motion" && !!s.activeMotionId) || (s.dockTab === "compare" && !!comparisonDoc(s))));
  const dockTab = useStore((s) => s.dockTab);
  const W = w, H = h;
  const small = W < 1200;
  // Under 900 px (a small window, or 200% zoom) the tree and the inspector share one side, one at a time: the view keeps more than half of the width
  const oneSide = W < 900;
  const [side, setSide] = useState<"tree" | "inspector">("inspector");
  const rightTab = useStore((s) => s.rightTab);
  const shownFinding = useStore((s) => s.activeFindingId);
  useEffect(() => setSide("inspector"), [rightTab, shownFinding]); // what was opened or selected is what is shown
  const toolOpen = useFlow((s) => s.module !== "autoscan");
  const bare = nothingOpen && rightTab === "guide" && !toolOpen;
  const leftW = oneSide || nothingOpen || layout.leftCollapsed ? 0 : clamp(layout.leftWidth, 180, Math.max(180, small ? W * 0.2 : W * 0.26));
  const rightW = bare || (layout.rightCollapsed && (!oneSide || layout.leftCollapsed)) ? 0 : clamp(layout.rightWidth, Math.min(264, W * 0.42), Math.max(Math.min(264, W * 0.42), small ? W * 0.29 : W * 0.34));
  // a low window (or 200% zoom) starts without the plot, so that the finding has room; a button in the view brings it
  const low = H < 560;
  const [lowPlot, setLowPlot] = useState(false);
  const dockH = hasDock && !(low && dockTab === "motion" && !lowPlot) ? clamp(layout.dockHeight, 170, Math.max(H < 560 ? 170 : 190, H * (H < 560 ? 0.38 : 0.5))) : 0;

  const drag = useRef<{ left: number; right: number; dock: number }>({ left: leftW, right: rightW, dock: dockH });

  // the movement belongs to the view and stands under it: tree and inspector keep the full height. A table (comparison, jobs, log) needs the full width.
  const under = dockTab === "motion";
  const dock = dockH > 0 && (
    <>
      <ResizeHandle
        orientation="horizontal"
        label="Resize the panel below the view"
        onReset={() => setLayout({ dockHeight: DEFAULT_LAYOUT.dockHeight })}
        onDrag={(d, phase) => {
          if (phase === "start") drag.current.dock = dockH;
          else setLayout({ dockHeight: clamp(drag.current.dock - d, 170, H * 0.6) });
        }}
      />
      <section className="mc-dock" style={{ height: dockH }} aria-label="Movement, comparison, jobs and log">
        <ErrorBoundary region="Panel below the view"><Dock /></ErrorBoundary>
      </section>
    </>
  );

  return (
    <div
      className="mc-app"
      style={{ ["--left-w" as string]: `${leftW}px`, ["--dock-h" as string]: `${dockH}px`, ["--right-w" as string]: `${rightW}px` }}
    >
      <ErrorBoundary region="Top bar"><TopBar /></ErrorBoundary>
      <ConnectionBanner />
      <ViewerOnlyBanner over={workspace === "stacks"} />
      <EndedRunNote />
      <div className="mc-main">
        {leftW > 0 && (
          <>
            <aside className="mc-panel mc-panel--left" style={{ width: leftW }} aria-label="Parts and checks">
              <ErrorBoundary region="Parts and checks"><Browser /></ErrorBoundary>
            </aside>
            <ResizeHandle
              orientation="vertical"
              label="Resize left panel"
              onReset={() => setLayout({ leftWidth: DEFAULT_LAYOUT.leftWidth })}
              onDrag={(d, phase) => {
                if (phase === "start") drag.current.left = leftW;
                else setLayout({ leftWidth: clamp(drag.current.left + d, 180, W * 0.4) });
              }}
            />
          </>
        )}
        <main className="mc-center" aria-label="3D viewport">
          <div className="mc-center__view">
            <ErrorBoundary region="Viewport"><Viewport /></ErrorBoundary>
            {hasDock && low && under && (
              <button type="button" className="mc-plottoggle" aria-expanded={lowPlot} onClick={() => setLowPlot(!lowPlot)}>{lowPlot ? "Hide the plot" : "Show the plot"}</button>
            )}
          </div>
          {under && dock}
        </main>
        {rightW > 0 && (
          <>
            <ResizeHandle
              orientation="vertical"
              label="Resize right panel"
              onReset={() => setLayout({ rightWidth: DEFAULT_LAYOUT.rightWidth })}
              onDrag={(d, phase) => {
                if (phase === "start") drag.current.right = rightW;
                else setLayout({ rightWidth: clamp(drag.current.right - d, 264, W * 0.45) });
              }}
            />
            <aside className="mc-panel mc-panel--right" style={{ width: rightW }} aria-label="Inspector">
              {oneSide && !nothingOpen && (
                <div className="mc-oneside">
                  <SegmentedControl ariaLabel="Side panel" size="sm" value={side} onChange={setSide} options={[{ value: "tree", label: "Parts and checks" }, { value: "inspector", label: "Inspector" }]} />
                </div>
              )}
              {oneSide && side === "tree" && !nothingOpen ? (
                <ErrorBoundary region="Parts and checks"><Browser /></ErrorBoundary>
              ) : (
                <ErrorBoundary region="Inspector"><RightPanel /></ErrorBoundary>
              )}
            </aside>
          </>
        )}
      </div>
      {!under && dock}
      {workspace === "stacks" && (
        <ErrorBoundary region="Stacks workspace"><StacksWorkspace /></ErrorBoundary>
      )}
      <ErrorBoundary region="Status bar"><StatusBar /></ErrorBoundary>
      <Preflight />
      <Toasts />
      <CommandPalette />
      <FileDialog />
      <CompareDialog />
      <StepChoiceDialog />
      <TrialExportDialog />
      <NewProjectDialog />
      <Shortcuts />
      <HelpDialogs />
      <ViewerContextMenu />
      <TooltipLayer />
    </div>
  );
}
