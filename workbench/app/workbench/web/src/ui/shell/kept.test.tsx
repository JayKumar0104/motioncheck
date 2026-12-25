/** Audit of rc3: names in what is written down ("resolved_failure", "verified_fixes", "credit") read as credit for a repair to a program that comes later. The page writes into the
 * browser's stores, into requests and into its log; none of it may hold such a name, also when a comparison that was full of them is open. */
import { afterEach, expect, it, vi } from "vitest";
import { old } from "../../test/oldComparison";
import { doc, motion } from "../../test/motionFixture";
import { asRecordedDoc } from "../../workflow/product";

const CREDIT = /resolved|verified|credit|fix(?:es|ed)?\b|repair|proven_by|confirmed_binding|after_proof/i;
afterEach(() => (vi.unstubAllGlobals(), vi.restoreAllMocks()));
const keep = () => { const m = new Map<string, string>(); return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) }; };

it("nothing that the page keeps or sends has a name that reads as credit for a repair", async () => {
  const local = keep(), session = keep(), sent: string[] = [];
  vi.stubGlobal("localStorage", local);
  vi.stubGlobal("sessionStorage", session);
  vi.stubGlobal("document", { querySelector: () => null, addEventListener: () => undefined });
  vi.stubGlobal("window", { addEventListener: () => undefined, open: () => null, innerWidth: 1440, innerHeight: 900 });
  const { client } = await import("../../workflow/api"), store = await import("../../store");
  const raw = { ...doc(motion()), source: { path: "/w/b.json", sha256: "b", kind: "motioncheck.project_result" }, project: { name: "bay", file: "/w/bay.toml" }, comparison: old() };
  expect(JSON.stringify(raw)).toMatch(CREDIT); // what comes in is full of them
  vi.spyOn(client, "load").mockImplementation((async (_p: string, project: string | null, generation: number) => ({ document: asRecordedDoc(raw), withheld: null, claim: { schema: "motioncheck.workbench-claim/1", path: "/w/b.json", sha256: "b", status: "imported", current: false, origin: "imported", credit: false, reasons: [], generation, project: { requested: project } } })) as never);
  vi.stubGlobal("fetch", async (url: string, o: { body?: string }) => { sent.push(url + " " + (o?.body ?? "")); return { ok: false, status: 404, text: async () => JSON.stringify({ error: { code: "not_found", message: "gone" } }), json: async () => ({ error: { message: "gone" } }) }; });
  await store.openEvidence("/w/b.json");
  store.saveSession();
  store.setLayout({ dockHeight: 230 });
  store.setDockTab("compare");
  store.selectCompareRow("fit/lower");
  const kept = [...local.m, ...session.m].map(([k, v]) => k + " " + v);
  expect(kept.length).toBeGreaterThan(1);
  for (const x of [...kept, ...sent, ...store.useStore.getState().log.map((l) => l.message + " " + (l.detail ?? ""))]) expect(x).not.toMatch(CREDIT);
  // and in the state itself, which a copy or a later part of the page would read
  expect(JSON.stringify(store.useStore.getState().docs.map((d) => d.comparison))).not.toMatch(CREDIT);
});
