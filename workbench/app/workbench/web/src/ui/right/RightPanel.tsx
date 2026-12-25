/** The inspector: one panel that follows what is selected or opened. Nothing selected: what to do next. */
import { ArrowLeft, X } from "lucide-react";
import { activeDoc, activeFinding, clearFindingState, escape, selectedSolids, setRightTab, useStore } from "../../store";
import { change, useFlow } from "../../workflow/modules";
import { useAuthoring } from "../../authoring/store";
import { IconButton } from "../controls/controls";
import { EditorPanel } from "../authoring/EditorPanel";
import { FastenersPanel } from "../authoring/FastenersPanel";
import { SuggestPanel } from "../authoring/SuggestPanel";
import { Guide } from "../workflow/Guide";
import { FindingsPanel } from "./FindingsPanel";
import { Inspector } from "./Inspector";
import { useRef } from "react";
import { useFollow } from "./follow";
import { NextStep } from "./NextStep";
import { CheckView, ProjectView } from "./ProjectView";

type View = "next" | "editor" | "fasteners" | "suggest" | "module" | "project" | "part" | "finding" | "findings" | "check";
const TITLE: Record<View, string> = {
  next: "Next step", editor: "Check", fasteners: "Fasteners", suggest: "Suggested checks", module: "", project: "Project", part: "Selection", finding: "Finding", findings: "Results", check: "Check",
};

export function useInspectorView(): View {
  const tab = useStore((s) => s.rightTab);
  const module = useFlow((s) => s.module);
  const step = useFlow((s) => s.step);
  const picked = useStore((s) => selectedSolids(s).length > 0 || (s.inspector.kind === "measurement" && !!s.measurement));
  const finding = useStore((s) => !!activeFinding(s));
  const result = useStore((s) => !!activeDoc(s));
  const editing = useAuthoring((s) => !!s.editor);
  const focused = useAuthoring((s) => !!s.focused);
  const checkShown = useStore((s) => !!s.preview?.fromCheck);
  if (tab === "editor") return editing ? "editor" : "next";
  if (tab === "fasteners" || tab === "suggest" || tab === "project") return tab;
  if (tab === "guide") return module !== "autoscan" || [1, 2, 3, 5].includes(step) ? "module" : "next";
  if (tab === "inspector" && picked) return "part";
  if (tab === "inspector" && focused && checkShown) return "check";
  if (finding) return "finding";
  return tab === "findings" && result ? "findings" : "next";
}

const MODULE_TITLE = { autoscan: "Possible problems (AutoScan)", ecad: "Board and enclosure (ECAD)", printability: "Printability" };

export function RightPanel() {
  const view = useInspectorView();
  const module = useFlow((s) => s.module);
  const step = useFlow((s) => s.step);
  const finding = useStore((s) => !!activeFinding(s));
  const passed = useStore((s) => activeFinding(s)?.verdict === "PASS");
  const editing = useAuthoring((s) => s.editor?.spec.id ?? null);
  const body = useRef<HTMLDivElement>(null);
  useFollow(body, view, useStore((s) => s.activeFindingId));
  const home = () => {
    change({ module: "autoscan", step: 0 });
    setRightTab(finding ? "findings" : "guide");
  };
  const title = view === "module" ? (module === "autoscan" && step === 5 ? "Check a revision" : module === "autoscan" && step === 3 ? "Turn suggestions into checks" : MODULE_TITLE[module]) : view === "finding" && passed ? "Result" : TITLE[view];
  const back =
    view === "part" && finding ? { label: "Back to the finding", run: () => (escape(), setRightTab("findings")) }
    : view === "finding" ? { label: "All results", run: () => (clearFindingState(), setRightTab("findings")) }
    : view === "module" && module === "autoscan" && step === 3 ? { label: "Back to the suggestions", run: () => change({ step: 2 }) }
    : null;
  const closes = ["fasteners", "suggest", "project", "module", "check", "findings"].includes(view);
  return (
    <div className="mc-panel__inner" data-view={view}>
      <div className="mc-insp__head">
        {back && <IconButton icon={ArrowLeft} size="sm" label={back.label} onClick={back.run} />}
        <h2>{title}</h2>
        <span className="spacer" />
        {closes && <IconButton icon={X} size="sm" label={`Close ${title}`} onClick={view === "check" ? escape : home} />}
      </div>
      {editing !== null && view !== "editor" && (
        <button type="button" className="mc-insp__resume" onClick={() => setRightTab("editor")}>
          The check <b>{editing}</b> is still open. Go back to it
        </button>
      )}
      <div className="mc-panel__body" id="right-panel" ref={body} tabIndex={-1}>
        {view === "next" ? <NextStep />
          : view === "editor" ? <EditorPanel />
          : view === "fasteners" ? <FastenersPanel />
          : view === "suggest" ? <SuggestPanel />
          : view === "module" ? <Guide />
          : view === "project" ? <ProjectView />
          : view === "part" ? <Inspector />
          : view === "check" ? <CheckView />
          : <FindingsPanel />}
      </div>
    </div>
  );
}
