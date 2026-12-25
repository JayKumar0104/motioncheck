/** The movement of the selected finding: one line to play and step it, then its gap plot. What is drawn between two measured positions is an exact
 * rigid pose of the movement and no evidence. */
import { useRef, useState } from "react";
import { ChevronFirst, ChevronLast, Ellipsis, Pause, Play, Ruler, StepBack, StepForward, Table2 } from "lucide-react";
import {
  activeDoc,
  activeMotion,
  clearProbe,
  measureAtPose,
  motionToEnd,
  motionToStart,
  probeCandidates,
  probeKey,
  probeTargets,
  runProbe,
  setLoop,
  setMotionValue,
  setProbeAgainst,
  setSpeed,
  stepMotion,
  togglePlay,
  useBinding,
  useStore,
  viewedCounterpart,
  viewedEvent,
} from "../../store";
import { SPEEDS, stepSize } from "../../store/playback";
import { fmtGap, fmtNum, fmtParam, unitLabel } from "../../format";
import { pairText } from "../../store/logic";
import { useResultNames } from "../lib/names";
import { Button, IconButton, NumberInput, cx } from "../controls/controls";
import { Menu, Popover } from "../controls/overlays";
import { useShallow } from "zustand/react/shallow";
import { MotionChart, usePlot } from "./MotionChart";
import { envelopeName } from "./chartData";

export function MotionHeader() {
  const m = useStore(activeMotion);
  if (!m) return <span className="spacer" />;
  return <Transport key={m.id} />;
}

export function MotionDock() {
  const m = useStore(activeMotion);
  return m ? <MotionChart key={m.id} /> : null;
}

function Transport() {
  const m = useStore(activeMotion)!;
  const playing = useStore((s) => s.playing);
  const value = useStore((s) => s.motionValue);
  const model = useStore((s) => s.model);
  const pm = useStore((s) => s.poseMeasure);
  const eventPair = useStore(useShallow((s) => viewedEvent(s)?.pair ?? null));
  const [asked, setAsked] = useState<number | null>(null); // the position at which the user asked: the answer stands on the button, also when it repeats the number on the model
  const labelOf = useResultNames();
  const binding = useBinding(); // rc2: is the loaded geometry this result's?
  const table = usePlot((s) => s.table);
  const st = stepSize(m.param);
  const env = envelopeName(m);
  const keys = new Set(model?.info.solids.map((x) => x.key) ?? []);
  const reason = !model
    ? "Open the model first"
    : !m.moving.some((k) => keys.has(k))
      ? env
        ? `The moving body is a declared envelope (${env}), not a part of the STEP file`
        : "The moving parts are not in the open model"
      : null;
  const what = env ? `${env} (a declared envelope, not a part)` : m.group ? `${m.group.name}, ${m.group.members.length} parts` : m.moving.map(labelOf).join(", ");
  return (
    <div className="mc-transport" role="toolbar" aria-label="Movement">
      <IconButton icon={ChevronFirst} size="sm" label="Start of the way" kbd="Home" onClick={motionToStart} />
      <IconButton icon={StepBack} size="sm" label={`Back ${fmtParam(st, m.param.unit)}. With Shift ten steps`} kbd="←" onClick={() => stepMotion(-1)} />
      <button type="button" className={cx("mc-play", playing && "is-on")} aria-label={playing ? "Pause" : "Play"} data-tip={playing ? "Pause" : "Play the movement"} data-tip-kbd="Space" onClick={togglePlay}>
        {playing ? <Pause size={15} strokeWidth={2} aria-hidden /> : <Play size={15} strokeWidth={2} aria-hidden />}
      </button>
      <IconButton icon={StepForward} size="sm" label={`Forward ${fmtParam(st, m.param.unit)}. With Shift ten steps`} kbd="→" onClick={() => stepMotion(1)} />
      <IconButton icon={ChevronLast} size="sm" label="End of the way" kbd="End" onClick={motionToEnd} />
      <NumberInput
        ariaLabel={`Position in ${m.param.unit}`}
        value={value}
        format={(v) => fmtNum(v, { minDecimals: 3, maxDecimals: 6 })}
        onCommit={(v) => setMotionValue(v)}
        suffix={unitLabel(m.param.unit)}
        width={122}
        tip={`Position on the way: type a value and press Enter.\n${m.param.convention ? `Convention of the result: ${m.param.convention}` : ""}`}
      />
      <span className="mc-transport__what ellipsis" data-tip={`Moving: ${m.group ? m.group.members.map((x) => x.alias).join(", ") : what}`}>
        {what}
      </span>
      <span className="spacer" />
      {!binding.ok && <span className="small mc-text-warn ellipsis" data-tip={binding.reason ?? ""} data-testid="geometry-binding">the view shows other geometry than this result's</span>}
      {binding.ok && binding.byDigestOnly && <span className="small faint" data-tip="The result records another machine's folders; the open files have the same content">same files, other folder</span>}
      {pm?.status === "error" && <span className="small mc-text-fail ellipsis" data-tip={pm.error} data-testid="posemeasure-error">not measured: {pm.error}</span>}
      <Button size="sm" icon={Table2} active={table} onClick={() => usePlot.setState({ table: !table })} tip="The same numbers as a table">Table</Button>
      <Button size="sm" icon={Ruler} onClick={() => (setAsked(value), void measureAtPose())} disabledReason={reason} busy={pm?.status === "running"} tip={`Measure ${eventPair ? pairText(eventPair, labelOf) : "the pair of this finding"} at this position. The answer says whether it is proven to be exact`}>
        {pm?.status === "done" && asked === value && pm.measurement ? `Measured: ${fmtGap(pm.measurement.distance_mm, pm.measurement.overlap)}` : "Measure here"}
      </Button>
      <More reason={reason} />
    </div>
  );
}

/** Speed, repeat and measuring along the way: rarely needed, so one step away. */
function More({ reason }: { reason: string | null }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const [picking, setPicking] = useState(false);
  const mode = usePlot((s) => s.mode);
  const speed = useStore((s) => s.speed);
  const loop = useStore((s) => s.loop);
  const against = useStore((s) => s.probeAgainst.mode);
  const aim = useStore((s) => probeTargets(s).mode);
  const targets = useStore(useShallow((s) => probeTargets(s).against));
  const candidates = useStore(useShallow((s) => probeCandidates(s)));
  const counterpart = useStore(useShallow((s) => viewedCounterpart(s)));
  const probe = useStore((s) => {
    const m = activeMotion(s);
    return m ? s.probes[probeKey(activeDoc(s), m.id)]?.status : undefined;
  });
  const labelOf = useResultNames();
  const names = (ks: string[]) => (ks.length <= 2 ? ks.map(labelOf).join(", ") : `${ks.length} parts`);
  return (
    <span ref={ref}>
      <IconButton icon={Ellipsis} size="sm" label="More for this movement" onClick={() => setOpen(true)} />
      {open && (
        <Menu
          anchor={ref}
          align="end"
          ariaLabel="More for this movement"
          onClose={() => setOpen(false)}
          items={[
            { kind: "header", id: "h0", label: "Height of the plot" },
            { id: "near", label: "Near the requirement", checked: mode === "near", onSelect: () => usePlot.setState({ mode: "near" }) },
            { id: "full", label: "Every gap", checked: mode === "full", onSelect: () => usePlot.setState({ mode: "full" }) },
            { kind: "separator", id: "sep0" },
            { kind: "header", id: "h1", label: "Speed" },
            ...SPEEDS.map((v) => ({ id: "s" + v, label: `${v}×`, checked: v === speed, onSelect: () => setSpeed(v) })),
            { id: "loop", label: "Repeat", checked: loop, onSelect: () => setLoop(!loop) },
            { kind: "separator", id: "sep" },
            { kind: "header", id: "h2", label: "Measure along the way, now" },
            { id: "run", label: probe === "done" ? "Measure 121 positions again" : "Measure 121 positions", detail: `against ${names(targets) || "nothing"}. No proof, no verdict`, disabledReason: reason ?? (probe === "running" ? "Measuring" : null), onSelect: () => void runProbe() },
            { id: "cp", label: counterpart.length ? `Against ${names(counterpart)}` : "Against the other part of this place", checked: against === "counterpart" && aim === "counterpart", disabledReason: counterpart.length ? null : "The open model has no such part", onSelect: () => setProbeAgainst({ mode: "counterpart" }) },
            { id: "all", label: `Against all ${candidates.length} other parts`, checked: aim === "all" || aim === "counterpart-fallback", onSelect: () => setProbeAgainst({ mode: "all" }) },
            { id: "pick", label: "Against chosen parts…", checked: against === "pick", onSelect: () => setPicking(true) },
            ...(probe ? [{ id: "clear", label: "Remove these points from the plot", onSelect: clearProbe }] : []),
          ]}
        />
      )}
      {picking && <PickParts anchor={ref} candidates={candidates} initial={targets} labelOf={labelOf} onClose={() => setPicking(false)} />}
    </span>
  );
}

function PickParts({ anchor, candidates, initial, labelOf, onClose }: { anchor: React.RefObject<HTMLElement | null>; candidates: string[]; initial: string[]; labelOf: (k: string) => string; onClose: () => void }) {
  const [sel, setSel] = useState<string[]>(initial.filter((k) => candidates.includes(k)));
  return (
    <Popover anchor={anchor} onClose={onClose} align="end" placement="top" ariaLabel="Parts to measure against" className="mc-pick">
      <h3 className="label">Measure against</h3>
      <div className="mc-pick__list">
        {candidates.map((k) => (
          <label key={k} className="mc-pick__row" data-tip={k}>
            <input type="checkbox" checked={sel.includes(k)} onChange={(e) => setSel(e.target.checked ? [...sel, k] : sel.filter((x) => x !== k))} />
            <span className="ellipsis">{labelOf(k)}</span>
          </label>
        ))}
      </div>
      <div className="row">
        <span className="spacer" />
        <Button size="sm" variant="ghost" onClick={onClose}>Cancel</Button>
        <Button size="sm" variant="primary" disabledReason={sel.length ? null : "Choose at least one part"} onClick={() => (setProbeAgainst({ mode: "pick", keys: sel }), onClose())}>Use {sel.length}</Button>
      </div>
    </Popover>
  );
}
