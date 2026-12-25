/** Phase 18: certified numbers are on the page only while the server confirms the result as current. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EvidenceDoc } from "../contract";
import { client } from "../workflow/api";
import { asStale } from "../workflow/claims";
import { asRecordedText } from "../workflow/product";
import { api } from "../api";
import { checkStale, openEvidence, refreshHealth, refreshStale, revalidateOpen, settleDocs, useStore } from "./index";

const path = "/p/r.json", sha = "a".repeat(64);
const doc = (proved: boolean): EvidenceDoc =>
  ({ source: { path, sha256: sha, kind: "motioncheck.project_result" }, findings: [{ id: "f", verdict: "PASS", margin: proved ? { margin_mm: 1, proved_mm: 0.9 } : { margin_mm: 1, proved_withheld: "why" } }],
    motions: [], warnings: [], unsupported: [] }) as unknown as EvidenceDoc;
const claim = (status: string) => ({ schema: "motioncheck.workbench-claim/1", path, sha256: sha, status, current: status === "current", origin: "run", credit: false, reasons: [], project: null });
const shown = () => useStore.getState().docs[0]?.findings[0].margin as unknown as { proved_mm?: number };
let now = "current";
beforeEach(() => {
  now = "current";
  useStore.setState({ docs: [], stale: {}, project: { path: "/p/p.toml" } as never, activeDocPath: null });      // current is a matter of a project
  vi.spyOn(client, "load").mockImplementation((async (_p: string, project: string | null, generation: number) => ({
    document: doc(now === "current"), withheld: now === "current" ? doc(false) : null, claim: { ...claim(now), generation, project: { requested: project } } })) as unknown as typeof client.load);
  vi.spyOn(client, "claim").mockImplementation((async (_p: string, project: string | null, _s: string, generation: number) => ({ ...claim(now), generation, project: { requested: project } })) as unknown as typeof client.claim);
});
afterEach(() => vi.restoreAllMocks());

it("shows the certificate of a current result, and takes it back when the claim changes", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
  now = "stale";
  await checkStale(path);
  expect(useStore.getState().stale[path].assessment?.status).toBe("stale");
  expect(shown().proved_mm).toBeUndefined();
  expect(useStore.getState().docs).toHaveLength(1);
});
it("certifies nothing while the claim is asked for or cannot be, and again when it is confirmed", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
  useStore.setState({ stale: { [path]: asStale({ status: "unavailable", reasons: ["no server"] }) } });
  expect(shown().proved_mm).toBeUndefined();
  refreshStale();
  expect(shown().proved_mm).toBeUndefined();
  await checkStale(path);
  expect(shown().proved_mm).toBe(0.9);
});
it("asks for the document again when a result that was opened without certificates becomes current", async () => {
  now = "stale";
  await openEvidence(path);
  expect(shown().proved_mm).toBeUndefined();
  now = "current";
  await checkStale(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
});
it("certifies nothing once the last confirmation is too old, while the next one hangs", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
  const t = Date.now();
  const clock = vi.spyOn(Date, "now").mockReturnValue(t + 14_000);
  settleDocs();
  expect(shown().proved_mm).toBe(0.9);
  clock.mockReturnValue(t + 16_000);
  settleDocs();
  expect(shown().proved_mm).toBeUndefined();
});
it("drops an answer that arrives after the connection was lost", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
  let answer = () => {};
  vi.spyOn(client, "claim").mockImplementation(((_p: string, project: string | null, _s: string, generation: number) =>
    new Promise((ok) => { answer = () => ok({ ...claim("current"), generation, project: { requested: project } }); })) as unknown as typeof client.claim);
  const asked = revalidateOpen();
  vi.spyOn(api, "health").mockRejectedValue(new Error("offline"));
  await refreshHealth();
  expect(useStore.getState().connection).toBe("lost");
  expect(shown().proved_mm).toBeUndefined();
  answer();
  await asked;
  expect(useStore.getState().stale[path].assessment?.status).toBe("unavailable");
  expect(shown().proved_mm).toBeUndefined();
  useStore.setState({ connection: "ok" });
});
it("a server that is stopped, not ended, never answers: after 15 s it counts as not answering, and nothing is certified", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(shown().proved_mm).toBe(0.9));
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  vi.stubGlobal("document", { querySelector: () => null });
  // as a browser does it: the request hangs until it is given up
  const asked = vi.fn((_url: string, o: { signal?: AbortSignal }) => new Promise((_, no) => o.signal?.addEventListener("abort", () => no(o.signal!.reason))));
  vi.stubGlobal("fetch", asked);
  try {
    const health = refreshHealth();
    await vi.advanceTimersByTimeAsync(14_000);
    expect(useStore.getState().connection).toBe("ok");
    await vi.advanceTimersByTimeAsync(1_100);
    await health;
    expect(asked).toHaveBeenCalled();
    expect(useStore.getState().connection).toBe("lost");
    expect(useStore.getState().healthError).toMatch(/no answer in 15 s/);
    expect(shown().proved_mm).toBeUndefined();
  } finally {
    vi.clearAllTimers();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    useStore.setState({ connection: "ok" });
  }
});
it("says of no fix that it is verified, in either order of the words", () => {
  for (const said of ["fix: VERIFIED by rerunning the same requirement", "1 verified fix(es)", "VERIFIED FIX gap"])
    expect(asRecordedText(said).replace("(preview: not verified)", "")).not.toMatch(/verified/i);
  expect(asRecordedText("no verified fix")).toBe("no verified fix");
});
