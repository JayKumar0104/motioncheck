import type { EvidenceDoc, Finding } from "../../contract";
import {
  focusPoint,
  selectFinding,
  setSection,
  setSelection,
  showEvent,
  useStore,
  viewStandardAt,
} from "../../store";
import { motionForFinding, pairText } from "../../store/logic";
import { fmtGap, fmtLowerMm, fmtSpan, noGap } from "../../format";
import { useResultNames } from "../lib/names";
import { docBinding } from "../../store";
import { eventTitle, incompleteEvents, witnesses } from "../../workflow/geometry";
import { AXIS_NAMES } from "../../workflow/product";
import { autoAxis, VIEW_FOR_AXIS } from "./Findings";
import { fmtTogether } from "../../workflow/product";
import { cutThrough } from "../../workflow/journey";

export function Witnesses({ doc, f }: { doc: EvidenceDoc; f: Finding }) {
  const model = useStore((s) => s.model);
  const preview = useStore((s) => s.preview);
  const bound = useStore((s) => docBinding(s, doc).ok); // rc2
  const motion = motionForFinding(doc, f);
  const name = useResultNames();
  const events = witnesses(f.events ?? motion?.events, motion);
  const partial = incompleteEvents(f.events ?? motion?.events, motion);
  if (!events.length && !partial.length) return null;
  return (
    <div className="wf wf-stack">
      {partial.map((event) => (
        <section key={event.event_id}>
          <h3>
            {eventTitle(event)} · {event.event_id}
          </h3>
          <div>
            {pairText([event.member_a, event.member_b].filter((x): x is string => !!x), name)}
            {typeof event.value === "number" ? ` at ${event.value} ${event.unit}` : ""}
            {Array.isArray(event.bracket_mm) ? ` (between ${fmtSpan(event.bracket_mm as [number, number], event.unit, 6, motion ? [motion.param.min, motion.param.max] : undefined).join(" and ")})` : ""}
          </div>
          <p className="wf-muted">
            The result records no points or distance for this event. A dimension that the view shows there was measured now, by the Workbench.
          </p>
        </section>
      ))}
      {events.map((event) => {
        const solids = [event.member_a, event.member_b];
        const allowed =
          !preview &&
          model &&
          bound &&
          solids.every((k) => model.meshes.some((m) => m.key === k));
        function show(section: boolean) {
          if (!allowed) return;
          const [a, b] = event.points;
          selectFinding(f.id, { frame: false });
          showEvent(event.kind, event.value);
          setSelection({ solids, faces: [] }, false);
          useStore.setState({
            hidden: {},
            measurement: {
              distance_mm: event.distance_mm,
              point_a_mm: a,
              point_b_mm: b,
              a: { solid: solids[0] },
              b: { solid: solids[1] },
              posed: true,
              exact: false, // visual review F8: the checker's closest approach of a sampled sweep, as recorded
              upper_bound: event.upper_bound,
              method: "checker record (closest approach of a sampled sweep), as recorded",
              note: event.kind + " · " + event.event_id,
            },
          });
          // Phase 15: the cut contains the recorded closest-approach pair (axis from the two points), never always Y
          const ax = autoAxis(solids, [a, b], model?.info);
          const boxes = solids.flatMap((k) => model?.info.solids.find((s) => s.key === k)?.bbox_mm ?? []);
          const parts = boxes.length === 12 ? [boxes.slice(0, 6), boxes.slice(6)] : [];
          setSection({ enabled: section, axis: ax, offset_mm: section ? cutThrough(a, ax, parts, ax).offset : a[ax], flip: false });
          if (section) viewStandardAt(VIEW_FOR_AXIS[ax], a);
          else focusPoint(a);
        }
        return (
          <section key={event.event_id}>
            <h3>
              {eventTitle(event)} · {event.event_id}
            </h3>
            <div>{pairText(solids, name)}</div>
            <code>
              {event.upper_bound && !noGap(event.distance_mm) ? "at most " : ""}
              {noGap(event.distance_mm) ? fmtGap(event.distance_mm, (event as { overlap?: boolean | null }).overlap) : fmtTogether([event.distance_mm], "mm", 4)[0]} as recorded at {fmtTogether([Number(event.value)], event.unit)[0]}
            </code>
            {event.upper_bound && (
              <p className="wf-muted">
                {event.searched
                  ? "What the checker's kernel found. Measured again, these parts come closer than this somewhere in this check, or how close they come could not be proven."
                  : `The checker measures this pair exactly only up to ${fmtLowerMm(event.exact_up_to_mm)}: the clearance is more than that, and which pair and pose are closest is not established.`}
              </p>
            )}
            <div className="wf-row">
              <button disabled={!allowed} onClick={() => show(false)}>
                Locate event
              </button>
              <button disabled={!allowed} onClick={() => show(true)}>
                Section here · {AXIS_NAMES[autoAxis(solids, event.points, model?.info)]}
              </button>
            </div>
          </section>
        );
      })}
    </div>
  );
}
