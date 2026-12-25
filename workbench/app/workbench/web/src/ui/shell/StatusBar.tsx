/** The one line at the bottom: what the mouse does now, what is selected, and the state of the server. */
import { useStore } from "../../store";
import { fmtMm, fmtXyz, plural } from "../../format";
import { useModelNames } from "../lib/names";
import { useShallow } from "zustand/react/shallow";
import { kbdText } from "../controls/controls";
import { useStacks } from "../../stacks/store";
import { useCommand } from "./useCommand";

export function StatusBar() {
  const model = useStore((s) => s.model);
  const loading = useStore((s) => s.modelLoading);
  const health = useStore((s) => s.health);
  const healthError = useStore((s) => s.healthError);
  const cursor = useStore((s) => s.cursor);
  const hoverSolid = useStore((s) => s.hoverSolid);
  const sel = useStore(useShallow((s) => ({ solids: s.selection.solids, faces: s.selection.faces.length })));
  const measureMode = useStore((s) => s.measureMode);
  const face = useStore((s) => s.selectMode === "face");
  const picks = useStore((s) => s.measurePicks.length);
  const pick = useStore((s) => s.pickRequest?.label ?? null);
  const viewer = useStore((s) => s.viewerStatus);
  const tess = model?.info.tessellation;
  const labelOf = useModelNames();
  const what = face ? "face" : "part";
  const stacks = useStacks((s) => s.workspace === "stacks");
  const keys = useCommand("shortcuts"), about = useCommand("about");
  const hint = stacks
    ? "Tolerance stacks are calculations. They give no verdict"
    : loading && !model
      ? `Reading ${loading}`
      : !model
    ? "Open a STEP file, or drop one anywhere"
    : pick
      ? `${pick}. Esc leaves`
      : measureMode
        ? `Measure: click the ${picks === 0 ? "first" : "second"} ${what}. Esc leaves`
        : sel.solids.length || sel.faces
          ? `${[sel.solids.length > 1 ? plural(sel.solids.length, "part") : sel.solids.length ? labelOf(sel.solids[0]) : "", sel.faces ? plural(sel.faces, "face") : ""].filter(Boolean).join(", ")} selected`
          : viewer === "ready"
            ? `Click selects a ${what}. Drag turns, scroll zooms, right-drag moves`
            : "The 3D view is not available; the lists, numbers and plots are";
  const bad = !!healthError || (!!health && !health.token_ok);
  return (
    <footer className="mc-status" role="status" aria-live="off">
      <span className="mc-status__item ellipsis">{hint}</span>
      <span className="spacer" />
      {hoverSolid && <span className="mc-status__item ellipsis">{labelOf(hoverSolid)}</span>}
      {cursor && (
        <span className="mc-status__item num" data-tip="Under the pointer, on the display mesh: approximate, not a measurement">
          {fmtXyz(cursor, { decimals: 2 })}
        </span>
      )}
      {model && (
        <span
          className="mc-status__item"
          data-tip={tess ? `Lengths in mm. The picture is drawn from a mesh that is within ${fmtMm(tess.linear_deflection_mm)} of the real surfaces; it is not used for verdicts or measurements, which come from the exact STEP bodies.` : "Lengths in mm"}
        >
          mm
        </span>
      )}
      <button type="button" className="mc-status__btn" data-tip-kbd={kbdText("?")} data-tip="Keyboard and mouse" onClick={keys.onClick}>
        Shortcuts
      </button>
      <button
        type="button"
        className="mc-status__btn"
        onClick={about.onClick}
        data-tip={bad ? "The Workbench server is not answering" : health ? `Server running on this Mac only. Workbench ${health.version}, checker engine ${health.tool_version}` : "Contacting the server"}
      >
        <span className={`mc-dot ${bad ? "mc-dot--err" : health ? "mc-dot--ok" : "mc-dot--idle"}`} aria-hidden /> {bad ? "Server not answering" : health ? "Local" : "Connecting"}
      </button>
    </footer>
  );
}
