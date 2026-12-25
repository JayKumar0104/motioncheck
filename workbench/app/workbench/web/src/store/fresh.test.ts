/** Audit of rc3, "untested": a guaranteed value while the clock is set back, while the tab is suspended, after the page was blocked. It may be shown for as long as the last
 * confirmation counts, by the clock on the wall and by one that nobody can set, and not a moment longer. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EvidenceDoc } from "../contract";
import { client } from "../workflow/api";
import { freshness, FRESH_MS } from "../workflow/product";
import { openEvidence, pageResumed, pageSuspended, revalidateOpen, settleDocs, useStore } from "./index";
import { isRecorded } from "../ui/lib/recorded";

const path = "/p/r.json", sha = "a".repeat(64), T0 = 1_766_000_000_000;
const doc = (proved: boolean): EvidenceDoc => ({ source: { path, sha256: sha, kind: "motioncheck.project_result" }, findings: [{ id: "f", verdict: "PASS", margin: proved ? { margin_mm: 1, proved_mm: 0.9 } : { margin_mm: 1 } }], motions: [], warnings: [], unsupported: [] }) as unknown as EvidenceDoc;
const claim = (generation: number, project: string | null, judged_at: number) => ({ schema: "motioncheck.workbench-claim/1", path, sha256: sha, status: "current", current: true, origin: "run", credit: false, reasons: [], generation, project: { requested: project }, judged_at, fresh_for_s: 15 });
const proved = () => (useStore.getState().docs[0]?.findings[0].margin as { proved_mm?: number }).proved_mm;
const recorded = () => isRecorded(useStore.getState().stale[path], "ok", Date.now());
let wall = T0, mono = 1000;
const pass = (ms: number) => ((wall += ms), (mono += ms));
beforeEach(async () => {
  [wall, mono] = [T0, 1000];
  vi.spyOn(Date, "now").mockImplementation(() => wall);
  vi.spyOn(performance, "now").mockImplementation(() => mono);
  useStore.setState({ docs: [], stale: {}, project: { path: "/p/p.toml" } as never, activeDocPath: null, connection: "ok" });
  vi.spyOn(client, "load").mockImplementation((async (_p: string, project: string | null, g: number) => ({ document: doc(true), withheld: doc(false), claim: claim(g, project, wall / 1000) })) as unknown as typeof client.load);
  vi.spyOn(client, "claim").mockImplementation((() => new Promise(() => undefined)) as unknown as typeof client.claim); // from now on nobody confirms anything
  await openEvidence(path);
  expect(proved()).toBe(0.9);
});
afterEach(() => vi.restoreAllMocks());

it("counts 15 seconds with a clock that runs as it should", () => {
  pass(14_900), settleDocs(), expect([proved(), recorded()]).toEqual([0.9, false]);
  pass(200), settleDocs(), expect([proved(), recorded()]).toEqual([undefined, true]);
});
it("a clock that is set back prolongs nothing", () => {
  pass(10_000);
  wall -= 3_600_000; // an hour back: the age by the wall is negative
  settleDocs();
  expect([proved(), recorded()]).toEqual([undefined, true]);
});
it("nor does one that is set back by less than the age", () => {
  pass(12_000);
  wall -= 10_000; // by the wall 2 seconds old, really 12
  settleDocs(), expect(proved()).toBe(0.9);
  pass(3_200); // by the wall 5.2 seconds, really 15.2
  settleDocs(), expect([proved(), recorded()]).toEqual([undefined, true]);
});
it("a clock that is set forward, or a computer that slept, ends it at once", () => {
  wall += 60_000; // the other clock can stand still while the computer sleeps
  settleDocs(), expect([proved(), recorded()]).toEqual([undefined, true]);
});
it("a suspended page holds nothing guaranteed, neither while it is suspended nor when it goes on", () => {
  pass(1_000);
  pageSuspended();
  expect([proved(), recorded()]).toEqual([undefined, true]);
  pageResumed(); // the answer to the new question has not come
  expect([proved(), recorded()]).toEqual([undefined, true]);
});
it("the rule itself: age by the wall and by the steady clock, whichever is more; before the confirmation is not after it", () => {
  const f = (now: number, steady?: number) => freshness("current", 1000, now, 500, steady);
  expect([f(1000 + FRESH_MS, 500 + FRESH_MS), f(1000 + FRESH_MS + 1, 500), f(1000, 500 + FRESH_MS + 1), f(999, 500)]).toEqual(["live", "unconfirmed", "unconfirmed", "unconfirmed"]);
});
/** Found by the walk `clock` (Dec 24, 20:13): one answer that never came, and the page did not ask again by itself: "unconfirmed" until the user did something. */
it("an answer that never comes does not end the asking: when it could not confirm anything any more, the page asks again", async () => {
  const ask = vi.mocked(client.claim); // it never answers
  ask.mockClear();
  void revalidateOpen();
  expect(ask).toHaveBeenCalledTimes(1);
  pass(4_000), void revalidateOpen(); // the next turn of the clock: the first question is still open
  expect(ask).toHaveBeenCalledTimes(1);
  pass(FRESH_MS - 4_000 + 1);
  ask.mockImplementation((async (p: string, project: string | null, _sha: string, g: number) => ({ ...claim(g, project, wall / 1000), path: p })) as unknown as typeof client.claim);
  await revalidateOpen();
  expect(ask).toHaveBeenCalledTimes(2);
  expect(recorded()).toBe(false);
});
