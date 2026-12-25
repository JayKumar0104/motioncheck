/** Log tab: API errors, viewer errors and events. Errors here are never results. */
import { homeText } from "../../workflow/product";
import { useEffect, useRef } from "react";
import { CircleAlert, Info, TriangleExclamationPoint } from "lucide-react";
import { useStore } from "../../store";
import { fmtClock } from "../../format";
import { CopyButton, EmptyState } from "../controls/controls";

export function LogDock() {
  const log = useStore((s) => s.log);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [log.length]);
  if (!log.length)
    return (
      <EmptyState title="Log is empty" compact>
        Errors from the server or the viewer, and notable events, appear here.
      </EmptyState>
    );
  const text = log
    .map((e) => `${fmtClock(e.t)} ${e.level.toUpperCase()} ${e.message}${e.detail ? `\n    ${e.detail}` : ""}`)
    .join("\n");
  return (
    <div className="mc-log">
      <div className="mc-log__bar">
        <span className="faint small">{log.length} entries</span>
        <span className="spacer" />
        <CopyButton text={text} label="Copy all" />
        <button type="button" className="mc-link-btn" onClick={() => useStore.setState({ log: [], unreadErrors: 0 })}>
          clear
        </button>
      </div>
      <div className="mc-log__list" ref={ref} role="log" aria-label="Log">
        {log.map((e) => {
          const I = e.level === "error" ? CircleAlert : e.level === "warn" ? TriangleExclamationPoint : Info;
          return (
            <div key={e.id} className={`mc-log__row mc-log__row--${e.level}`}>
              <span className="num faint">{fmtClock(e.t)}</span>
              <I size={12} strokeWidth={1.9} className="mc-log__icon" aria-hidden />
              <span className="mc-log__msg">
                {homeText(e.message)}
                {e.detail && <span className="mono faint mc-log__detail">{homeText(e.detail)}</span>}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
