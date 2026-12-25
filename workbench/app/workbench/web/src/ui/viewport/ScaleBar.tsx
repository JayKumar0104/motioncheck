/** Scale bar (bottom-left) from the camera's mm per pixel at the target. Approximate in perspective. */
import { useStore } from "../../store";
import { scaleBar } from "../lib/ticks";
import { fmtNum } from "../../format";

export function ScaleBar() {
  const mmPerPx = useStore((s) => s.mmPerPx);
  const projection = useStore((s) => s.projection);
  const sb = mmPerPx ? scaleBar(mmPerPx, 96) : null;
  if (!sb) return null;
  const digits = sb.mm < 1 ? Math.min(6, Math.max(0, -Math.floor(Math.log10(sb.mm)))) : 0;
  return (
    <div
      className="mc-scalebar"
      aria-label={`Scale: ${sb.mm} mm`}
      data-tip={
        projection === "perspective"
          ? "Scale at the orbit target (perspective: approximate elsewhere)"
          : "Scale (orthographic)"
      }
    >
      <div className="mc-scalebar__bar" style={{ width: Math.round(sb.px) }} />
      <span className="num">{fmtNum(sb.mm, { decimals: digits })} mm</span>
    </div>
  );
}
