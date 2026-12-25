import type { EvidenceDoc } from "../../contract";

/** Results that can be compared (project results, not comparisons themselves). */
export function comparableDocs(docs: EvidenceDoc[]): EvidenceDoc[] {
  return docs.filter((d) => !d.comparison && /project_result|result/.test(d.source.kind ?? ""));
}

/** A default before/after pair: the two most recently opened comparable results (older = before). */
export function comparablePair(docs: EvidenceDoc[]): [EvidenceDoc, EvidenceDoc] | null {
  const c = comparableDocs(docs);
  if (c.length < 2) return null;
  return [c[c.length - 2], c[c.length - 1]];
}
