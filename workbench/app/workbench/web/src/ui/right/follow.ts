/** What had the keyboard is gone with the thing that was closed: a menu entry, the button "Save and run", the running check. The browser then puts the focus on the
 * page's body, and the next Tab starts at the top of the window. So a form that opens and a finding that opens take it. This is meant for every way they open, a run,
 * a file, a comparison, but it happens only when at that moment nothing else has the keyboard and the user is not at work in the 3D view or the plot. */
import { useEffect, type RefObject } from "react";

/** Where the mouse was pressed last, if no key was pressed since. A press in the 3D view leaves the focus on the body, too, and the user is there all the same. */
let pressed: Element | null = null;
export const press = (at: Element | null): void => void (pressed = at);
if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
  window.addEventListener("pointerdown", (e) => press(e.target instanceof Element ? e.target : null), true);
  window.addEventListener("keydown", () => press(null), true);
}
export const nowhere = (d: Document = document): boolean => {
  const a = d.activeElement;
  if (a && a !== d.body && a.isConnected) return false;
  return !(pressed?.isConnected && pressed.closest(".mc-viewport, .mc-dock"));
};
/** A form is there to be filled in: its first control. A finding is there to be read: the panel itself, from which Tab goes on inside. */
export function targetOf(view: string, panel: HTMLElement): HTMLElement | null {
  if (view === "editor") return panel.querySelector<HTMLElement>('.mc-editor__body :is(button, input, select, textarea):not([disabled], [aria-disabled="true"])');
  return view === "finding" ? panel : null;
}
/** `what` is open in `view` of the panel. A menu or a dialog that closes gives the focus back a moment later, often to something that is gone: looked at twice, each
 * time at what holds the keyboard then. */
export function useFollow(panel: RefObject<HTMLElement | null>, view: string, what: string | null): void {
  useEffect(() => {
    const go = () => {
      if (panel.current && nowhere()) targetOf(view, panel.current)?.focus({ preventScroll: true });
    };
    go();
    const t = setTimeout(go, 80);
    return () => clearTimeout(t);
  }, [panel, view, what]);
}
