/** When a finding, or a position on its way, has come to rest, its gap is measured, so that the model carries a dimension. Once per place: what could
 * not be measured is not asked for again. The camera turns to the gap only at a place that was gone to (a finding, first violation, smallest gap), never
 * while the user moves the parts. */
import { useEffect, useRef } from "react";
import { activeFinding, measureShownGap, useStore, viewedEvent, type WorkbenchState } from "../../store";

export const SETTLE_MS = 180;
/** The place on screen as one word; "" when there is nothing to measure or something else has the view. */
export function placeOf(s: WorkbenchState): string {
  const f = activeFinding(s);
  if (!f || !s.model || s.playing || s.preview || s.measureMode) return "";
  return JSON.stringify([s.activeDocPath, f.id, s.model.info.model_id, s.activeMotionId, s.motionValue, s.motionEvent]);
}

export function useShownGap(): void {
  const place = useStore(placeOf);
  const empty = useStore((s) => !s.poseMeasure && !s.measurement && !s.measuring);
  const tried = useRef("");
  const looked = useRef("");
  useEffect(() => {
    if (!place) tried.current = "";
    if (!place || !empty || tried.current === place) return;
    const t = setTimeout(() => {
      tried.current = place;
      const s = useStore.getState();
      const v = viewedEvent(s);
      const event = v ? (v.exact ? `${s.activeFindingId}:${v.kind}` : "") : `${s.activeFindingId}`;
      const look = !!event && looked.current !== event;
      if (event) looked.current = event;
      void measureShownGap(look).then((done) => {
        // measured and later cleared (the parts moved away and back): it may be asked for again
        if (done && tried.current === place) tried.current = "";
      });
    }, SETTLE_MS);
    return () => clearTimeout(t);
  }, [place, empty]);
  // another finding: the camera may turn again
  const id = useStore((s) => s.activeFindingId);
  useEffect(() => void (looked.current = ""), [id]);
}
