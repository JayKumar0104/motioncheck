/**
 * The single viewer instance (lane V's engine behind ViewerAPI). Created once, mounted once per host element, so React
 * StrictMode's double effects never create two WebGL contexts.
 */
import type { ViewerAPI } from "../contract";
import { createViewer } from "../viewer";

let instance: ViewerAPI | null = null;
let createError: string | null = null;
let mountedOn: HTMLElement | null = null;

export function ensureViewer(): { viewer: ViewerAPI | null; error: string | null } {
  if (instance || createError) return { viewer: instance, error: createError };
  try {
    instance = createViewer();
  } catch (e) {
    createError = e instanceof Error ? e.message : String(e);
  }
  return { viewer: instance, error: createError };
}

/** Mount the viewer into `el` unless it is already mounted there. Throws what mount throws. */
export function mountViewer(el: HTMLElement): void {
  if (!instance || mountedOn === el) return;
  instance.mount(el);
  mountedOn = el;
}

/** Start the view again after its graphics context was lost: the engine keeps what it drew and draws it once more. Throws what mount throws. */
export function restartViewer(): void {
  const el = mountedOn;
  if (!instance || !el) return;
  instance.dispose();
  mountedOn = null;
  mountViewer(el);
}

export function getViewer(): ViewerAPI | null {
  return mountedOn ? instance : null;
}

/** Run a viewer call, swallowing (and reporting) engine errors so the UI keeps working. */
export function withViewer(fn: (v: ViewerAPI) => void, onError?: (msg: string) => void): void {
  const v = getViewer();
  if (!v) return;
  try {
    fn(v);
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    console.error("viewer:", e);
    onError?.(msg);
  }
}

// Dev only: the viewer and the store hold live state; a hot update reloads the page instead of mixing old and new.
if (import.meta.hot) import.meta.hot.accept(() => location.reload());
