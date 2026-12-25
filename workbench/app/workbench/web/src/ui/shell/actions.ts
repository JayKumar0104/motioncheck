/**
 * Command registry shared by the menus, the keyboard handler, the command finder and the tools in the view. Every command has a plain verb and
 * says why it is unavailable instead of silently doing nothing.
 */
import { ownRun } from "../../store/runs";
import {
  activeDoc,
  comparisonDoc,
  activeFinding,
  activeMotion,
  cancelJob,
  closeAll,
  escape,
  fitAll,
  fitSelection,
  focusSearch,
  isolate,
  jumpFirstFailure,
  jumpMarker,
  jumpWorst,
  measureAtPose,
  motionToEnd,
  motionToStart,
  openDialog,
  redoView,
  resetView,
  runProbe,
  screenshot,
  selectedSolids,
  selectFinding,
  setCompareDialogOpen,
  setDockTab,
  setGhostOthers,
  setHidden,
  setLayout,
  setPaletteOpen,
  setRightTab,
  setSection,
  setSelectMode,
  showAll,
  startRevision,
  stepMotion,
  toggleMeasureMode,
  togglePlay,
  toggleProjection,
  toggleTransparency,
  undoView,
  toast,
  useStore,
  viewStandard,
  type WorkbenchState,
} from "../../store";
import type { StandardView } from "../../contract";
import { checkOrder } from "../../store/logic";
import { viewerOnlyDisabled } from "../../workflow/viewerOnly";
import { change } from "../../workflow/modules";
import { comparablePair } from "../dialogs/compareLogic";
import { exportReport, openGroupForm, redoEdit, runVerification, saveEdit, startNew, undoEdit, useAuthoring } from "../../authoring/store";
import { FORMS, NEW_FORMS } from "../../authoring/forms";
import { saveStack, setWorkspace, useStacks } from "../../stacks/store";
import { openNewProjectDialog } from "../authoring/NewProjectDialog";
import { askOptions } from "../../workflow/preflight";

export interface Command {
  id: string;
  label: string;
  group: "File" | "Edit" | "View" | "Check" | "Movement" | "Tools" | "Help";
  kbd?: string;
  run: () => void;
  /** null when available, else why not. */
  unavailable: (s: WorkbenchState) => string | null;
  /** it starts a job or writes a report: off, with the reason, when this server only shows (workflow/viewerOnly.ts) */
  job?: true;
  /** for a switch: is it on? */
  on?: (s: WorkbenchState) => boolean;
}

const always = () => null;
const noModel = (s: WorkbenchState) => (s.model ? null : s.modelLoading ? "The model is still being read" : "Open a STEP file first");
const needModel = (s: WorkbenchState) =>
  !s.model ? noModel(s) : s.viewerStatus === "unavailable" || s.viewerStatus === "lost" ? "The 3D view is not available" : null;
const needSelection = (s: WorkbenchState) => needModel(s) ?? (selectedSolids(s).length ? null : "Select a part first");
const needMotion = (s: WorkbenchState) => (activeMotion(s) ? null : "Select a finding with a movement first");
const running = ownRun; // a run of another project is not this one's: neither in its way nor its to cancel

export function runCompareCommand(): void {
  const s = useStore.getState();
  if (comparisonDoc(s)) return setDockTab("compare");
  setCompareDialogOpen(true);
}

export function compareUnavailable(s: WorkbenchState): string | null {
  if (comparisonDoc(s)) return null; // inspecting an open comparison needs no job
  const vo = viewerOnlyDisabled(s.health); // Phase 16 (W3)
  if (vo) return vo;
  if (comparablePair(s.docs)) return null;
  return "Open two results (before and after) to compare them";
}

/** Why the checks cannot run now, or null. */
export function runUnavailable(s: WorkbenchState): string | null {
  if (s.connection !== "ok") return "The Workbench server is not answering";
  if (!s.project) return "Create or open a project with checks first";
  if (running(s)) return "The checks are running";
  const doc = useAuthoring.getState().doc;
  if (doc && doc.path === s.project.path) {
    if (doc.read_only) return "This project is read-only: make a working copy to run it";
    if (!doc.checks.length) return "Add a check first";
  }
  return null;
}

const VIEWS: [StandardView, string, string][] = [
  ["iso", "Isometric", "0"],
  ["front", "Front", "1"],
  ["back", "Back", "2"],
  ["left", "Left", "3"],
  ["right", "Right", "4"],
  ["top", "Top", "5"],
  ["bottom", "Bottom", "6"],
];

function nextFinding(dir: 1 | -1): void {
  const s = useStore.getState();
  const order = checkOrder(activeDoc(s)?.findings ?? []);
  if (!order.length) return;
  const i = order.findIndex((f) => f.id === s.activeFindingId);
  setRightTab("findings");
  selectFinding(order[i < 0 ? (dir > 0 ? 0 : order.length - 1) : (i + dir + order.length) % order.length].id);
}
const needFindings = (s: WorkbenchState) => (activeDoc(s)?.findings.length ? null : "Run the checks or open a result first");
/** A tool that opens in the inspector. */
const tool = (module: "autoscan" | "ecad" | "printability", step = 0) => () => {
  setWorkspace("model");
  change({ module, ...(module === "autoscan" ? { step } : {}) });
  setRightTab("guide");
};
const needEditable = (s: WorkbenchState) => {
  const doc = useAuthoring.getState().doc;
  return !s.project ? "Create or open a project first" : !doc ? "The project is still being read" : doc.read_only ? "This project is read-only: make a working copy" : null;
};

const TABLE: Command[] = [
  // ---- File
  { id: "new-project", label: "New project from STEP…", group: "File", kbd: "N", run: () => openNewProjectDialog(), unavailable: always },
  { id: "open", label: "Open…", group: "File", kbd: "Mod+O", run: () => openDialog("any"), unavailable: always },
  { id: "open-result", label: "Open a saved result…", group: "File", run: () => openDialog("result"), unavailable: always },
  {
    id: "save", label: "Save check", group: "File", kbd: "Mod+S",
    run: () => (useStacks.getState().workspace === "stacks" ? void saveStack() : void saveEdit()),
    unavailable: () => (useAuthoring.getState().editor?.dirty || useStacks.getState().dirty ? null : "Everything is saved"),
  },
  {
    id: "export-report", job: true, label: "Export report…", group: "File", run: () => void exportReport(),
    unavailable: (s) => (!s.project ? "Open a project first" : !useAuthoring.getState().doc ? "The project is still being read" : activeDoc(s)?.findings.length ? null : "No result is on the screen: run the checks, or open a result"),
  },
  { id: "screenshot", label: "Save picture of the view", group: "File", run: screenshot, unavailable: needModel },
  {
    id: "close-all", label: "Close project", group: "File", run: closeAll,
    unavailable: (s) => (s.project || s.model || s.docs.length ? null : "Nothing is open"),
  },
  // ---- Edit
  {
    id: "undo", label: "Undo", group: "Edit", kbd: "Mod+Z", run: () => (undoEdit() ? undefined : undoView()),
    unavailable: (s) => (useAuthoring.getState().past.length || s.viewUndo.length ? null : "Nothing to undo"),
  },
  {
    id: "redo", label: "Redo", group: "Edit", kbd: "Mod+Shift+Z", run: () => (redoEdit() ? undefined : redoView()),
    unavailable: (s) => (useAuthoring.getState().future.length || s.viewRedo.length ? null : "Nothing to redo"),
  },
  { id: "search", label: "Find a part", group: "Edit", kbd: "/", run: focusSearch, unavailable: noModel },
  { id: "palette", label: "Find a command…", group: "Edit", kbd: "Mod+K", run: () => setPaletteOpen(true), unavailable: always },
  {
    id: "group-new", label: "Group parts…", group: "Edit", kbd: "G",
    run: () => {
      setRightTab("project");
      openGroupForm();
    },
    unavailable: (s) => needEditable(s) ?? needModel(s),
  },
  { id: "escape", label: "Leave tool, clear selection", group: "Edit", kbd: "Esc", run: escape, unavailable: always },
  // ---- View
  { id: "fit", label: "Fit", group: "View", kbd: "F", run: fitSelection, unavailable: needModel },
  { id: "fit-all", label: "Fit everything", group: "View", kbd: "Shift+F", run: fitAll, unavailable: needModel },
  ...VIEWS.map(([v, label, k]): Command => ({ id: "view-" + v, label, group: "View", kbd: k, run: () => viewStandard(v), unavailable: needModel })),
  { id: "hide", label: "Hide", group: "View", kbd: "H", run: () => setHidden(selectedSolids(useStore.getState()), true), unavailable: needSelection },
  {
    id: "isolate", label: "Isolate", group: "View", kbd: "I",
    run: () => {
      const s = useStore.getState();
      const sel = selectedSolids(s);
      isolate(s.isolated ? null : sel);
    },
    unavailable: (s) => needModel(s) ?? (selectedSolids(s).length || s.isolated ? null : "Select a part first"),
    on: (s) => !!s.isolated,
  },
  {
    id: "show-all", label: "Show all", group: "View", kbd: "Shift+H", run: showAll,
    unavailable: (s) => needModel(s) ?? (Object.keys(s.hidden).length || s.isolated || Object.keys(s.opacity).length ? null : "Every part is shown"),
  },
  { id: "transparency", label: "See through", group: "View", kbd: "T", run: () => toggleTransparency(), unavailable: needModel, on: (s) => Object.keys(s.opacity).length > 0 },
  {
    id: "section", label: "Section", group: "View", kbd: "S",
    run: () => setSection({ enabled: !useStore.getState().section.enabled }), unavailable: needModel, on: (s) => s.section.enabled,
  },
  {
    id: "section-flip", label: "Cut the other side", group: "View", kbd: "Shift+S",
    run: () => setSection({ flip: !useStore.getState().section.flip, enabled: true }), unavailable: needModel,
  },
  { id: "measure", label: "Measure", group: "View", kbd: "M", run: () => toggleMeasureMode(), unavailable: needModel, on: (s) => s.measureMode },
  { id: "select-parts", label: "Select parts", group: "View", run: () => setSelectMode("part"), unavailable: needModel, on: (s) => s.selectMode === "part" },
  { id: "select-faces", label: "Select faces", group: "View", run: () => setSelectMode("face"), unavailable: needModel, on: (s) => s.selectMode === "face" },
  {
    id: "ghost-toggle", label: "Fade parts that are not involved", group: "View", kbd: "X",
    run: () => setGhostOthers(!useStore.getState().ghostOthers), unavailable: needModel, on: (s) => s.ghostOthers,
  },
  { id: "projection", label: "Perspective", group: "View", kbd: "O", run: toggleProjection, unavailable: needModel, on: (s) => s.projection === "perspective" },
  { id: "edges", label: "Edges", group: "View", kbd: "E", run: () => useStore.setState((s) => ({ edges: !s.edges })), unavailable: needModel, on: (s) => s.edges },
  { id: "axes", label: "Axes", group: "View", kbd: "A", run: () => useStore.setState((s) => ({ axes: !s.axes })), unavailable: needModel, on: (s) => s.axes },
  { id: "reset-view", label: "Reset view", group: "View", kbd: "R", run: resetView, unavailable: needModel },
  {
    id: "toggle-left", label: "Parts and checks", group: "View",
    run: () => setLayout({ leftCollapsed: !useStore.getState().layout.leftCollapsed }), unavailable: always, on: (s) => !s.layout.leftCollapsed,
  },
  {
    id: "toggle-right", label: "Inspector", group: "View",
    run: () => setLayout({ rightCollapsed: !useStore.getState().layout.rightCollapsed }), unavailable: always, on: (s) => !s.layout.rightCollapsed,
  },
  {
    id: "toggle-dock", label: "Panel below the view", group: "View", kbd: "P",
    run: () => setLayout({ dockCollapsed: !useStore.getState().layout.dockCollapsed }), unavailable: always, on: (s) => !s.layout.dockCollapsed,
  },
  { id: "tab-motion", label: "Movement and gap plot", group: "View", run: () => setDockTab("motion"), unavailable: needMotion },
  { id: "tab-compare", label: "Comparison", group: "View", run: () => setDockTab("compare"), unavailable: (s) => (comparisonDoc(s) ? null : "Check a revision first") },
  { id: "tab-findings", label: "Results of all checks", group: "View", run: () => (useStore.setState({ activeFindingId: null }), escape(), setRightTab("findings")), unavailable: needFindings },
  { id: "tab-jobs", label: "Jobs", group: "View", run: () => setDockTab("jobs"), unavailable: always },
  { id: "tab-log", label: "Log", group: "View", run: () => setDockTab("log"), unavailable: always },
  // ---- Check
  { id: "run-check", job: true, label: "Run checks", group: "Check", kbd: "Mod+Enter", run: () => void runVerification(), unavailable: runUnavailable },
  { id: "run-options", job: true, label: "Run with options…", group: "Check", run: () => (askOptions(), void runVerification()), unavailable: runUnavailable },
  {
    id: "cancel-check", label: "Cancel running check", group: "Check",
    run: () => {
      const j = running(useStore.getState());
      if (j) void cancelJob(j.id);
    },
    unavailable: (s) => (running(s) ? null : "No check of this project is running"),
  },
  ...NEW_FORMS.map((f): Command => ({ id: "add-" + f, label: FORMS[f].title + "…", group: "Check", run: () => startNew(f), unavailable: needEditable })),
  {
    id: "revise", job: true, label: "Check a revised STEP…", group: "Check", run: () => startRevision(),
    unavailable: (s) => (!s.project ? "Open a project first" : !s.project.inputs.length ? "This project names no STEP file" : running(s) ? "The checks are running" : null),
  },
  { id: "compare", label: "Compare two results…", group: "Check", run: runCompareCommand, unavailable: compareUnavailable },
  { id: "finding-prev", label: "Previous check", group: "Check", kbd: "[", run: () => nextFinding(-1), unavailable: needFindings },
  { id: "finding-next", label: "Next check", group: "Check", kbd: "]", run: () => nextFinding(1), unavailable: needFindings },
  // ---- Movement
  {
    id: "jump-ff", label: "First violation", group: "Movement", kbd: "J", run: () => void jumpFirstFailure(),
    unavailable: (s) => needMotion(s) ?? (activeMotion(s)?.first_failure ? null : "This movement has no violation"),
  },
  {
    id: "jump-worst", label: "Smallest measured gap", group: "Movement", kbd: "W", run: () => void jumpWorst(),
    unavailable: (s) => needMotion(s) ?? (activeMotion(s)?.worst ? null : "The result records no smallest gap for this movement"),
  },
  { id: "play", label: "Play or pause the movement", group: "Movement", kbd: "Space", run: togglePlay, unavailable: needMotion },
  { id: "step-fwd", label: "Step forward", group: "Movement", kbd: "→", run: () => stepMotion(1), unavailable: needMotion },
  { id: "step-back", label: "Step back", group: "Movement", kbd: "←", run: () => stepMotion(-1), unavailable: needMotion },
  { id: "to-start", label: "Start of the way", group: "Movement", kbd: "Home", run: motionToStart, unavailable: needMotion },
  { id: "to-end", label: "End of the way", group: "Movement", kbd: "End", run: motionToEnd, unavailable: needMotion },
  { id: "mark-next", label: "Next marked position", group: "Movement", run: () => jumpMarker(1), unavailable: needMotion },
  { id: "mark-prev", label: "Previous marked position", group: "Movement", run: () => jumpMarker(-1), unavailable: needMotion },
  { id: "measure-pose", label: "Measure at this position", group: "Movement", run: () => void measureAtPose(), unavailable: (s) => needMotion(s) ?? (s.model ? null : "Load the model first") },
  { id: "probe", label: "Measure at 121 positions along the way", group: "Movement", run: () => void runProbe(), unavailable: (s) => needMotion(s) ?? (s.model ? null : "Load the model first") },
  // ---- Tools
  { id: "tool-autoscan", job: true, label: "Find possible problems (AutoScan)", group: "Tools", run: () => {
    tool("autoscan", 1)();
    change({ autostart: true }); // named, so it starts, if need be when the model is there; it can be cancelled
  }, unavailable: (s) => (s.model || s.modelLoading ? null : "Open a STEP file first") },
  { id: "tool-suggest", label: "Suggest checks from holes, hinges and slides…", group: "Tools", run: () => setRightTab("suggest"), unavailable: noModel },
  { id: "tool-ecad", job: true, label: "Board and enclosure (ECAD)…", group: "Tools", run: tool("ecad"), unavailable: always },
  { id: "tool-print", job: true, label: "Printability…", group: "Tools", run: tool("printability"), unavailable: noModel },
  { id: "tool-fasteners", label: "Fasteners…", group: "Tools", run: () => setRightTab("fasteners"), unavailable: always },
  {
    id: "workspace-toggle", label: "Tolerance stacks", group: "Tools", kbd: "\\",
    run: () => setWorkspace(useStacks.getState().workspace === "model" ? "stacks" : "model"), unavailable: always, on: () => useStacks.getState().workspace === "stacks",
  },
  // ---- Help
  { id: "shortcuts", label: "Keyboard and mouse", group: "Help", kbd: "?", run: () => void import("./Shortcuts").then((m) => m.openShortcuts()), unavailable: always },
  { id: "plot-help", label: "How to read the gap plot", group: "Help", run: () => void import("./HelpDialogs").then((m) => m.openHelp("plot")), unavailable: always },
  { id: "about", label: "About MotionCheck", group: "Help", run: () => void import("./HelpDialogs").then((m) => m.openHelp("about")), unavailable: always },
];

/** Every command; one that starts a job is off when this server only shows, whatever else it would say. */
export const COMMANDS: Command[] = TABLE.map((c) => (c.job ? { ...c, unavailable: (s) => viewerOnlyDisabled(s.health) ?? c.unavailable(s) } : c));

export function command(id: string): Command {
  const c = COMMANDS.find((x) => x.id === id);
  if (!c) throw new Error("unknown command " + id);
  return c;
}

/** Run a command if available; returns whether it ran. A refusal is said: a key has no place for its reason, and a button's state can be a moment old. */
export function runCommand(id: string): boolean {
  const c = command(id);
  const why = c.unavailable(useStore.getState());
  if (why) {
    const say = `${c.label.replace(/…$/, "")}: ${why}`;
    if (!useStore.getState().toasts.some((t) => t.message === say)) toast("info", say);
    return false;
  }
  c.run();
  return true;
}
export { activeFinding };
