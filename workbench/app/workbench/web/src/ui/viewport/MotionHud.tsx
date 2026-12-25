/** One line at the lower edge of the view: where on the way the parts are drawn, and which recorded place that is. A place that the result does
 * not record is called an interpolated pose: the parts stand exactly there, but nothing was checked at that very position. */
import { activeFinding, activeMotion, bothOf, useStore } from "../../store";
import { eventInView } from "../../store/logic";
import { firstWord, markText, smallWord } from "../../workflow/story";

export function MotionHud() {
  const m = useStore(activeMotion);
  const value = useStore((s) => s.motionValue);
  const scene = useStore((s) => s.scene);
  const finding = useStore(activeFinding);
  const picked = useStore((s) => s.motionEvent);
  const preview = useStore((s) => !!s.preview);
  const both = useStore(bothOf);
  const pm = useStore((s) => s.poseMeasure);
  if (preview) return null;
  if (!m) return scene && (scene.removed?.length || scene.posed?.length) ? <div className="mc-hud">Shown as in the step {scene.id ?? "of this check"}: parts may be removed or moved</div> : null;
  const view = eventInView(finding, m, value, picked);
  const pair = view?.pair ?? null;
  const here = pm?.status === "done" && pm.value === value && pm.motionId === m.id && pm.measurement && pair && pm.pair.every((k) => pair.includes(k)) ? pm.measurement : null;
  const measured = m.tracks.sampled.some((s) => Math.abs(s.value - value) < 1e-9);
  const name = view?.exact ? (view.kind === "first" ? firstWord(m) : view.kind === "scenario" ? "Worst tolerance case, drawn as nominal" : smallWord(m, finding)) : value <= m.param.min ? "Start of the way" : value >= m.param.max ? "End of the way" : measured ? "Measured position" : "Interpolated pose";
  const mark = markText(finding, m, view, value, name, here);
  return (
    <div className="mc-hud" aria-live="off" data-testid="hud" data-tip={!view?.exact && !measured ? "The parts are drawn exactly at this position of the movement. The checker did not evaluate this very position" : undefined}>
      {both && <span className="ellipsis">{both}</span>}
      <b className="num">{mark.what}</b>
      <span className="num" data-testid={view?.exact ? "hud-event" : undefined}>{mark.where}</span>
      <span className="muted">{mark.range}</span>
    </div>
  );
}
