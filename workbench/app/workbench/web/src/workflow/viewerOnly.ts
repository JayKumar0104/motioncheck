/** Viewer-only: without a qualified result channel the server starts no job and writes no report (503 viewer_only, server/channel.py). Opening, inspecting and
 * measuring keep working. This file is the one place of that rule on the page (audit of rc2: the scan, ECAD and Printability looked usable):
 *   - `starts` names the requests, the same as the server does (tests/test_phase19_ux.py compares the two);
 *   - every function that leads to one asks `refusal` first, so that nothing is copied, saved or asked before the refusal;
 *   - every control that calls such a function is a JobButton, or a command marked `job`: off, with the reason (ui/shell/clicks.test.tsx presses them all). */
import type { Health } from "../contract";

/** The server's reason when it runs viewer-only, else null (an older server without `mode` is full). */
export function viewerOnlyReason(h: Health | null | undefined): string | null {
  if (!h || h.mode !== "viewer_only") return null;
  return h.viewer_only?.reason || "no qualified result channel on this host";
}

/** The text of a control that is off, or null when jobs can run. */
export function viewerOnlyDisabled(h: Health | null | undefined): string | null {
  const r = viewerOnlyReason(h);
  return r ? `Viewer-only: ${r}` : null;
}

/** Does this request start work in a child process, or write a report? The server refuses these in viewer-only mode. */
export function starts(method: string, path: string): boolean {
  const parts = path.replace(/^\/?api\//, "").replace(/\?.*$/, "").split("/");
  if (method !== "POST") return false;
  if (parts[0] === "modules") return (parts.length === 3 && parts[2] === "jobs") || ["ecad/scene", "printability/review_bundle"].includes(parts.slice(1).join("/"));
  return ["jobs", "report/bundle"].includes(parts.join("/"));
}

let health: Health | null = null;
const listeners = new Set<(what: string, refused: boolean) => void>();
/** The store tells what the server last said (store/store.ts). */
export const noteHealth = (h: Health | null): void => void (health = h);
/** For tests: hears of every attempt to start something. */
export const onStart = (f: (what: string, refused: boolean) => void): (() => void) => (listeners.add(f), () => void listeners.delete(f));

/** Asked first by whatever starts a job or a report: null, or the words of the refusal. */
export function refusal(what: string): string | null {
  const why = viewerOnlyDisabled(health);
  for (const f of listeners) f(what, !!why);
  return why && `${why}. No ${what} was started.`;
}

/** The last gate, in both request functions of the page: in viewer-only mode such a request does not leave it. */
export function assertAllowed(method: string, path: string): void {
  const why = starts(method, path) ? viewerOnlyDisabled(health) : null;
  if (why) throw Error(`${why}. Nothing was started.`);
}
