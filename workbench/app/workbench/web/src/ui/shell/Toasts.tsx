/** Transient notifications. Errors also go to the Log tab; nothing here is ever a result. */
import { homeText } from "../../workflow/product";
import { CircleAlert, Info, TriangleExclamationPoint, X } from "lucide-react";
import { dismissToast, setDockTab, useStore } from "../../store";

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  if (!toasts.length) return null;
  return (
    <div className="mc-toasts" role="region" aria-label="Notifications" aria-live="polite">
      {toasts.map((t) => {
        const I = t.level === "error" ? CircleAlert : t.level === "warn" ? TriangleExclamationPoint : Info;
        return (
          <div key={t.id} className={`mc-toast mc-toast--${t.level}`} role={t.level === "error" ? "alert" : "status"}>
            <I size={14} strokeWidth={1.9} className="mc-toast__icon" aria-hidden />
            <div className="mc-toast__body">
              <div className="mc-toast__msg">{homeText(t.message)}</div>
              {t.todo && <div className="mc-toast__todo">{homeText(t.todo)}</div>}
              {t.detail && <div className="mc-toast__detail mono">{homeText(t.detail)}</div>}
              <div className="mc-toast__actions">
                {t.action && (
                  <button
                    type="button"
                    className="mc-link-btn"
                    onClick={() => {
                      t.action!.run();
                      dismissToast(t.id);
                    }}
                  >
                    {t.action.label}
                  </button>
                )}
                {t.level === "error" && (
                  <button type="button" className="mc-link-btn" onClick={() => (setDockTab("log"), dismissToast(t.id))}>
                    Open log
                  </button>
                )}
              </div>
            </div>
            <button
              type="button"
              className="mc-ibtn mc-ibtn--xs"
              aria-label="Dismiss"
              onClick={() => dismissToast(t.id)}
            >
              <X size={12} strokeWidth={1.75} aria-hidden />
            </button>
          </div>
        );
      })}
    </div>
  );
}
