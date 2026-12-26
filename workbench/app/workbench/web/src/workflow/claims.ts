import type { EvidenceDoc } from "../contract";
import { client } from "./api";
import { assess, label, type Assessment } from "./logic";
import { asRecordedDoc, asRecordedText, freshness, setFreshFor } from "./product";
import { withCasePlaces } from "../store/logic";
import type { StaleInfo } from "../store/store";

let generation = 0;
// Phase 16 (W2): when the server last confirmed each result as current (kept through a failed refresh or a lost
// connection, forgotten when the server says the result is not current)
const lastVerified = new Map<string, number>();
export function verifiedSince(path: string): number | undefined {
  return lastVerified.get(path);
}
/** Phase 18: a result that is current comes with a second document, without its certificates. Which one is shown follows from what is known
 * now: certified only while the page says "verified current" too, that is on a working connection and within FRESH_MS of the server's last
 * confirmation. A confirmation that is renewed quietly every few seconds holds until then. */
const twins = new WeakMap<EvidenceDoc, { certified: EvidenceDoc; withheld: EvidenceDoc }>();
export function shownDoc(doc: EvidenceDoc, st: StaleInfo | undefined, connection: string, now = Date.now()): EvidenceDoc {
  const t = twins.get(doc);
  const live = connection === "ok" && freshness(st?.assessment?.status, st?.checkedAt, now, st?.checkedSteady) === "live";
  return t ? (live ? t.certified : t.withheld) : doc;
}
/** The server says "current" of a result whose document came without certificates (a file was put back, another project was
 * opened): it has to be asked for the document again. */
export function lacksCertificates(doc: EvidenceDoc, st?: StaleInfo): boolean {
  return st?.assessment?.status === "current" && !twins.has(doc) && initial.has(doc);
}
export const sameDoc = (a: EvidenceDoc, b: EvidenceDoc) => a.source.path === b.source.path && a.source.sha256 === b.source.sha256;
const requests = new Map<string, number>();
const initial = new WeakMap<EvidenceDoc, { project: string | null; result: Assessment }>();
export function invalidateRequests(path?: string) {
  if (path) requests.delete(path);
  else requests.clear();
}
export async function loadSnapshot(path: string, project: string | null) {
  invalidateRequests(path);
  const id = ++generation;
  const response = await client.load(path, project, id);
  // Legacy snapshots can be read as history only. rc2 (QA F10): displayed prose never claims a verified fix.
  if ("source" in response) return withCasePlaces(asRecordedDoc(response as EvidenceDoc));
  const { claim } = response;
  const doc = response.document && withCasePlaces(asRecordedDoc(response.document));
  if (!doc?.source || !Array.isArray(doc.findings))
    throw Error(claim?.reasons?.[0]?.message || "Malformed evidence document");
  const result = said(assess(claim, doc.source.path, doc.source.sha256, id, project));
  setFreshFor(claim.fresh_for_s);
  initial.set(doc, { project, result });
  if (response.withheld) {
    const twin = { certified: doc, withheld: withCasePlaces(asRecordedDoc(response.withheld)) };
    initial.set(twin.withheld, { project, result });
    twins.set(doc, twin);
    twins.set(twin.withheld, twin);
  }
  if (result.status === "current") lastVerified.set(doc.source.path, Math.min(Date.now(), result.judgedAt ?? Infinity));   // Phase 16 (W2)
  return doc;
}
/** The server's reasons as the page may repeat them. */
const said = <T extends { reasons: string[] }>(a: T): T => ({ ...a, reasons: a.reasons.map(asRecordedText) });
export function initialStatus(doc: EvidenceDoc, project: string | null) {
  const loaded = initial.get(doc);
  return loaded?.project === project ? loaded.result : undefined;
}
/** When the server looked at the files, on both clocks of this page. */
function judged(result: Assessment): { checkedAt: number; checkedSteady: number } {
  const now = Date.now(), checkedAt = Math.min(now, result.judgedAt ?? Infinity);
  return { checkedAt, checkedSteady: performance.now() - (now - checkedAt) };
}
export function asStale(result?: Assessment): StaleInfo {
  // rc2: when the claim was last confirmed (a CURRENT older than FRESH_MS is shown as unconfirmed)
  return { assessment: result, stale: result?.status === "stale", reasons: result?.reasons ?? [],
    // Phase 19: on the server's look at the files; a clock that is ahead does not make it last longer
    ...(result ? judged(result) : {}) };
}
export function historical(st?: StaleInfo) {
  return st?.assessment?.status === "current" ? null : label(st?.assessment).toUpperCase();
}
/** Re-claim the result's bytes. `quiet` (rc2 periodic revalidation) keeps the shown assessment until the answer
 * arrives instead of flashing "pending"; a newer request always supersedes an older one (older replies dropped). */
export async function refreshClaim(
  doc: EvidenceDoc,
  project: string | null,
  apply: (s: StaleInfo) => void,
  opts: { quiet?: boolean } = {},
) {
  const id = ++generation;
  const { path, sha256 } = doc.source;
  requests.set(path, id);
  if (!opts.quiet) apply(asStale());
  let result: Assessment;
  try {
    const c = await client.claim(path, project, sha256, id);
    result = said(assess(c, path, sha256, id, project));
    setFreshFor(c.fresh_for_s);
  } catch (e) {
    result = { status: "unavailable", reasons: [String(e)] };
  }
  if (requests.get(path) === id) {
    requests.delete(path);
    const info = asStale(result);
    if (result.status === "current" && info.checkedAt != null) lastVerified.set(path, info.checkedAt);
    else if (result.status !== "unavailable") lastVerified.delete(path);
    apply({ ...info, verifiedAt: lastVerified.get(path) });
  }
}
