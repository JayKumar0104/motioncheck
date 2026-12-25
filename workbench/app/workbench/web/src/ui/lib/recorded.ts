/**
 * Is a verdict on screen only a record? (Phase 17, P8.) A verdict is shown as the live one only while the server has
 * confirmed, on a working connection and within the last seconds, that it is this project's current verification. In every
 * other state (imported, stale, missing, revision, unconfirmed, connection lost, viewer-only …) it is shown neutral and
 * says "as recorded", wherever it appears and at every width.
 */
import { useSyncExternalStore } from "react";
import { activeDoc, useStore, type StaleInfo } from "../../store";
import { freshness } from "../../workflow/product";

export function isRecorded(st: StaleInfo | undefined, connection: string, now: number): boolean {
  return connection !== "ok" || freshness(st?.assessment?.status, st?.checkedAt, now, st?.checkedSteady) !== "live";
}

// a confirmation ages without any store change: one clock for every view that asks
const ageing = new Set<() => void>();
let clock: ReturnType<typeof setInterval> | null = null;
function subscribe(changed: () => void): () => void {
  const off = useStore.subscribe(changed);
  ageing.add(changed);
  clock ??= setInterval(() => ageing.forEach((f) => f()), 2000);
  return () => {
    off();
    ageing.delete(changed);
    if (!ageing.size && clock !== null) {
      clearInterval(clock);
      clock = null;
    }
  };
}

/** For the verdicts of one open result (default: the selected one). Renders again only when the answer changes. */
export function useRecorded(path?: string | null): boolean {
  const read = () => {
    const s = useStore.getState();
    const p = path === undefined ? activeDoc(s)?.source.path : path;
    return isRecorded(p ? s.stale[p] : undefined, s.connection, Date.now());
  };
  return useSyncExternalStore(subscribe, read, read);
}
