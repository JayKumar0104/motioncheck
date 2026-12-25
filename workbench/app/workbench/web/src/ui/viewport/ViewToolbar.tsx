/** The tools of the view, by name, along its top edge; under them the settings of the tool in use. They are the commands of the View menu. */
import { useRef, useState } from "react";
import { Box, Eye, EyeOff, Focus, MousePointer2, RotateCcw, Ruler, Scan, SquareScissors, ChevronDown } from "lucide-react";
import { setSection, setPickRequest, setSelectMode, toggleMeasureMode, useStore } from "../../store";
import { fmtNum } from "../../format";
import { Button, cx, kbdText, NumberInput, SegmentedControl, Slider, type Icon } from "../controls/controls";
import { Menu, type MenuItem } from "../controls/overlays";
import { command, runCommand } from "../shell/actions";
import { useCommand } from "../shell/useCommand";

const AXES = ["X", "Y", "Z"] as const;

function Tool({ id, icon: I, name, tip }: { id: string; icon: Icon; name: string; tip: string }) {
  const c = command(id);
  const { disabledReason: why, onClick } = useCommand(id);
  const on = useStore((s) => c.on?.(s));
  return (
    <button
      type="button"
      className={cx("mc-tool", on && "is-on", why && "is-disabled")}
      aria-pressed={c.on ? !!on : undefined}
      aria-disabled={why ? true : undefined}
      data-tip={why ? `${name}: ${why}` : tip}
      data-tip-kbd={c.kbd ? kbdText(c.kbd) : undefined}
      onClick={() => !why && onClick()}
    >
      <I size={17} strokeWidth={1.75} aria-hidden />
      <span>{name}</span>
    </button>
  );
}

function ToolMenu({ icon: I, name, tip, items, on }: { icon: Icon; name: string; tip: string; items: MenuItem[]; on?: boolean }) {
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const why = useStore(command("fit").unavailable);
  return (
    <>
      <button
        ref={ref}
        type="button"
        className={cx("mc-tool", on && "is-on", why && "is-disabled")}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-disabled={why ? true : undefined}
        data-tip={why ? `${name}: ${why}` : tip}
        onClick={() => !why && setOpen(!open)}
      >
        <I size={17} strokeWidth={1.75} aria-hidden />
        <span>
          {name}
          <ChevronDown size={11} strokeWidth={2} aria-hidden />
        </span>
      </button>
      {open && <Menu anchor={ref} ariaLabel={name} onClose={() => setOpen(false)} items={items} />}
    </>
  );
}

const item = (id: string, label?: string): MenuItem => {
  const c = command(id);
  return { id, label: label ?? c.label, kbd: c.kbd, checked: c.on?.(useStore.getState()), disabledReason: c.unavailable(useStore.getState()), onSelect: () => void runCommand(id) };
};

export function ViewToolbar() {
  const face = useStore((s) => s.selectMode === "face");
  return (
    <div className="mc-viewtools">
      <div className="mc-viewtool" role="toolbar" aria-label="View tools">
        <ToolMenu
          icon={MousePointer2}
          name="Select"
          tip={face ? "A click takes one face" : "A click takes a whole part. Cmd-click adds one"}
          on={face}
          items={[item("select-parts", "Parts"), item("select-faces", "Faces")]}
        />
        <Tool id="fit" icon={Scan} name="Fit" tip="Show the selected part, or everything, as large as it fits" />
        <ToolMenu icon={Box} name="Orient" tip="Look from the front, the top, …" items={["iso", "front", "back", "left", "right", "top", "bottom"].map((v) => item("view-" + v))} />
        <span className="mc-viewtool__sep" />
        <Tool id="hide" icon={EyeOff} name="Hide" tip="Hide the selected parts. Undo brings them back" />
        <Tool id="isolate" icon={Focus} name="Isolate" tip="Show only the selected parts; press again for the others" />
        <Tool id="show-all" icon={Eye} name="Show all" tip="Bring back every hidden or see-through part" />
        <span className="mc-viewtool__sep" />
        <Tool id="section" icon={SquareScissors} name="Section" tip="Cut the model open" />
        <Tool id="measure" icon={Ruler} name="Measure" tip="Distance between two parts or faces" />
        <Tool id="reset-view" icon={RotateCcw} name="Reset" tip="The view as it was at first: every part, no cut" />
      </div>
      <ToolSettings />
    </div>
  );
}

/** What the tool in use needs, and how to leave it. A pick for a form comes first, then measuring, then the cut. */
function ToolSettings() {
  const pick = useStore((s) => s.pickRequest);
  const measuring = useStore((s) => s.measureMode);
  const busy = useStore((s) => s.measuring);
  const picks = useStore((s) => s.measurePicks.length);
  const face = useStore((s) => s.selectMode === "face");
  const section = useStore((s) => s.section);
  const bbox = useStore((s) => s.model?.info.bbox_mm);
  if (pick)
    return (
      <div className="mc-toolbar2 is-pick" role="status">
        <MousePointer2 size={14} strokeWidth={1.75} aria-hidden />
        <span>{pick.label}</span>
        <Button size="sm" onClick={() => setPickRequest(null)} kbd="Esc">Cancel</Button>
      </div>
    );
  if (measuring)
    return (
      <div className="mc-toolbar2" role="status">
        <SegmentedControl
          ariaLabel="Measure between"
          size="sm"
          value={face ? "face" : "part"}
          onChange={setSelectMode}
          options={[{ value: "part", label: "Parts" }, { value: "face", label: "Faces" }]}
        />
        <span>{busy ? "Measuring…" : `Click the ${picks ? "second" : "first"} ${face ? "face" : "part"}`}</span>
        <Button size="sm" onClick={() => toggleMeasureMode(false)} kbd="Esc">Done</Button>
      </div>
    );
  if (section.enabled && bbox) {
    const lo = bbox[section.axis], hi = bbox[section.axis + 3];
    return (
      <div className="mc-toolbar2" role="group" aria-label="Section">
        <SegmentedControl
          ariaLabel="Cut across"
          size="sm"
          value={String(section.axis) as "0" | "1" | "2"}
          onChange={(v) => setSection({ axis: Number(v) as 0 | 1 | 2 })}
          options={AXES.map((a, i) => ({ value: String(i) as "0" | "1" | "2", label: a, tip: `Cut across ${a}` }))}
        />
        <Slider ariaLabel="Place of the cut" min={lo} max={hi} step={Math.max(1e-6, hi - lo) / 1000} value={Math.min(hi, Math.max(lo, section.offset_mm))} onChange={(v) => setSection({ offset_mm: v })} />
        <NumberInput ariaLabel="Place of the cut in mm" value={section.offset_mm} format={(v) => fmtNum(v, { decimals: 3 })} onCommit={(v) => setSection({ offset_mm: v })} suffix="mm" width={96} />
        <Button size="sm" active={section.flip} onClick={() => setSection({ flip: !section.flip })} tip="Cut away the other side" kbd="Shift+S">Other side</Button>
        <Button size="sm" onClick={() => setSection({ enabled: false })} kbd="Esc">Done</Button>
      </div>
    );
  }
  return null;
}
