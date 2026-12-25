/** Phase 19 (asked for by lane mceng): a confirmation is as old as the look at the files, not as the arrival of the answer. An answer that was held up
 * for 20 s speaks of files of 20 s ago and certifies nothing. `judged_at` is taken by the server before it reads the first file, on the clock of
 * this same machine. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EvidenceDoc } from "../contract";
import { client } from "../workflow/api";
import { FRESH_MS, freshness, setFreshFor } from "../workflow/product";
import { checkStale, openEvidence, useStore } from "./index";

const path = "/p/r.json", sha = "a".repeat(64), T0 = 1_800_000_000_000;
const doc = (proved: boolean) =>
  ({ source: { path, sha256: sha, kind: "motioncheck.project_result" }, findings: [{ id: "f", verdict: "PASS", margin: proved ? { margin_mm: 1, proved_mm: 0.9 } : { margin_mm: 1, proved_withheld: "why" } }], motions: [], warnings: [], unsupported: [] }) as unknown as EvidenceDoc;
const blank = useStore.getState();
let clock = T0, judged = T0, extra: object = {};
const claim = (project: string | null, generation: number) => ({ schema: "motioncheck.workbench-claim/1", path, sha256: sha, status: "current", current: true, origin: "run", credit: false, reasons: [], project: { requested: project }, generation, judged_at: judged / 1000, fresh_for_s: 15, ...extra });
const proved = () => (useStore.getState().docs[0]?.findings[0].margin as { proved_mm?: number } | undefined)?.proved_mm;
beforeEach(() => {
  clock = judged = T0;
  extra = {};
  vi.spyOn(Date, "now").mockImplementation(() => clock);
  useStore.setState({ docs: [], stale: {}, project: { path: "/p/p.toml" } as never, activeDocPath: null });
  vi.spyOn(client, "load").mockImplementation((async (_: string, p: string | null, g: number) => ({ document: doc(true), withheld: doc(false), claim: claim(p, g) })) as unknown as typeof client.load);
  vi.spyOn(client, "claim").mockImplementation((async (_: string, p: string | null, _s: string, g: number) => claim(p, g)) as unknown as typeof client.claim);
});
afterEach(() => {
  setFreshFor(undefined);
  vi.restoreAllMocks();
  useStore.setState(blank, true);
});

it("an answer that is 20 s late certifies nothing when a result is opened", async () => {
  clock = T0 + 20_000;
  await openEvidence(path);
  expect(proved()).toBeUndefined();
});
it("a late renewal does not bring certified numbers back; a prompt one does", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(proved()).toBe(0.9));
  clock = T0 + 21_000; // the answer to a question of 20 s ago
  judged = T0 + 1_000;
  await checkStale(path);
  expect(proved()).toBeUndefined();
  judged = clock;
  await checkStale(path);
  expect(proved()).toBe(0.9);
});
it("the date that is shown is the server's look at the files", async () => {
  clock = T0 + 6_000;
  await openEvidence(path);
  expect(useStore.getState().stale[path].checkedAt).toBe(T0);
});
it("a server clock that is ahead does not make a confirmation last longer", async () => {
  judged = T0 + 60_000;
  await openEvidence(path);
  expect(useStore.getState().stale[path].checkedAt).toBe(T0);
});
it("the server may shorten the time, never lengthen it", async () => {
  extra = { fresh_for_s: 5 };
  await openEvidence(path);
  expect([freshness("current", T0, T0 + 4_000), freshness("current", T0, T0 + 6_000)]).toEqual(["live", "unconfirmed"]);
  extra = { fresh_for_s: 3600 };
  await checkStale(path);
  expect(freshness("current", T0, T0 + FRESH_MS + 1)).toBe("unconfirmed");
});
