/** Two short pages of the Help menu: how to read the gap plot, and what this program is and is not. */
import { create } from "zustand";
import { Dialog } from "../controls/overlays";
import { useStore } from "../../store";

const useHelp = create<{ page: "plot" | "about" | null }>(() => ({ page: null }));
export const openHelp = (page: "plot" | "about") => useHelp.setState({ page });
const close = () => useHelp.setState({ page: null });

export function HelpDialogs() {
  const page = useHelp((s) => s.page);
  const health = useStore((s) => s.health);
  if (!page) return null;
  if (page === "plot")
    return (
      <Dialog title="How to read the gap plot" onClose={close} width={600}>
        <div className="mc-prose">
          <p>Left to right is the way of the moving parts. Upwards is the gap between two of them.</p>
          <dl>
            <dt>Measured</dt>
            <dd>
              A point: the gap found at that position. Between flat parts it is exact. Between curved parts it is exact where that has been proven; otherwise it is the closest place that was found, and is
              called “at most”. It says nothing about the positions between two points.
            </dd>
            <dt>Guaranteed at least</dt>
            <dd>
              The filled area. Between two measured positions the gap can be smaller than at both. The area shows what is proven there: a part that moves 1 mm can close a gap by
              1 mm at most.
            </dd>
            <dt>Required</dt>
            <dd>The dashed line: the gap that you asked for.</dd>
            <dt>Too close, overlap</dt>
            <dd>The striped stretches: there the checker found less than you asked for, or two parts in the same place.</dd>
            <dt>Not settled</dt>
            <dd>Neither proven clear nor a violation. It is not a pass.</dd>
          </dl>
          <p>
            Drag in the plot, or use the arrow keys, to move the parts. The model shows the exact position on the line; a position between two measured ones is an interpolated pose of the movement, and
            its gap is measured when you stop there.
          </p>
          <p>The area belongs to one pair, which is named above the plot. When the result is not confirmed as current, nothing is guaranteed and the area is not drawn.</p>
        </div>
      </Dialog>
    );
  return (
    <Dialog title="About MotionCheck" onClose={close} width={520}>
      <div className="mc-prose">
        <p>Checks clearances and assembly paths in STEP files, on this Mac only. Nothing is uploaded.</p>
        <dl>
          <dt>Workbench</dt>
          <dd>{health?.version ?? "not known"} (preview)</dd>
          <dt>Checker engine</dt>
          <dd>{health?.tool_version ?? "not known"}</dd>
          <dt>Geometry kernel</dt>
          <dd>{health?.kernel ?? "not known"}</dd>
          <dt>Python</dt>
          <dd>{health?.python ?? "not known"}</dd>
        </dl>
        <p>
          A result speaks for rigid parts as drawn. It does not cover friction, flex, cables or force, does not approve a build or a repair, and does not say that hardware is safe to use. Suggestions of
          AutoScan are leads, not requirements.
        </p>
      </div>
    </Dialog>
  );
}
