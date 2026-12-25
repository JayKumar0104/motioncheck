/** Names of solids on screen (Phase 17, P3): never one name for two solids, never another model's labels for a result. */
import { useMemo } from "react";
import { activeDoc, docBinding, useStore } from "../../store";
import { docSolids, solidNamer } from "../../store/logic";

/** Names for views of the selected result: the loaded model's labels when it is the result's own geometry, else the names
 * the result itself uses. */
export function useResultNames(): (key: string) => string {
  const solids = useStore((s) => (docBinding(s).ok ? (s.model?.info.solids ?? null) : null));
  const doc = useStore(activeDoc);
  return useMemo(() => solidNamer(solids ?? docSolids(doc)), [solids, doc]);
}

/** Names for views of the loaded model itself. */
export function useModelNames(): (key: string) => string {
  const solids = useStore((s) => s.model?.info.solids ?? null);
  return useMemo(() => solidNamer(solids), [solids]);
}
