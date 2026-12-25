/** Phase 19 (critic's second look, D): what the open project asks for itself between the two parts of a suggestion. The server answers for the scan and the project;
 * every sentence is its own. As long as it has not answered nothing is ticked for the user, and when it cannot answer that is said. */
import { useEffect, useState } from "react";
import { useAuthoring } from "../../authoring/store";
import { useStore } from "../../store";
import { client, type Against } from "../../workflow/api";
import type { Review } from "../../workflow/logic";

export type Known = { state: "asked" | "known" | "unknown" } & Against;
const none = (state: Known["state"]): Known => ({ state, proposals: {}, findings: {} });

export function useAgainst(review: Review | undefined): Known {
  const scan = review?.module.name === "autoscan" ? review.raw?.path : undefined;
  const project = useStore((s) => s.project?.path);
  const text = useAuthoring((s) => (s.doc?.path === project ? s.doc?.sha256 : undefined)); // a check that was added or changed: asked again
  const [known, set] = useState<Known>(none("asked"));
  useEffect(() => {
    if (!scan || !project) return set(none("known")); // no project, so no check of its own
    let late = false;
    set(none("asked"));
    client.against(scan, project).then(
      (a) => late || set({ state: "known", proposals: a.proposals ?? {}, findings: a.findings ?? {} }),
      () => late || set(none("unknown")),
    );
    return () => void (late = true);
  }, [scan, project, text]);
  return known;
}

/** What is ticked when the form opens: the suggestion that the user came for, unless the project asks for more between these parts already, or nobody knows. */
export function tickedAtFirst(wanted: string[], known: Known): string[] {
  if (known.state !== "known") return [];
  return wanted.slice(0, 1).filter((id) => !(known.proposals[id] ?? []).some((c) => c.weaker || !c.preselect));
}
