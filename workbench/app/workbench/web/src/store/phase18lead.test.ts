/** Phase 18: where a finished check leads: to the finding that did not pass and, with a baseline, to the comparison; never away
 * from an open form, and never for another project's check. */
import { afterEach, describe, expect, it, vi } from "vitest";
import type { EvidenceDoc, Job } from "../contract";
import { api } from "../api";
import { client } from "../workflow/api";
import * as store from "./store";
import { doc, model } from "../test/motionFixture";

vi.mock("../workflow/preflight", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../workflow/preflight")>()),
  previewRun: async () => true, // the run was confirmed
}));
const { useStore } = store;
const blank = useStore.getState();
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

let n = 0;
/** Run a check of /work/p.toml to its end; `result` is what the server then answers for its file. */
async function run(result: EvidenceDoc, tab: "guide" | "editor" = "guide", project = "/work/p.toml") {
  const id = `job-${++n}`;
  const job = (state: string) =>
    ({ id, kind: "project_check", state, argv: [], request: { kind: "project_check", project: "/work/p.toml" }, outputs: { result: result.source.path }, verdict: result.verdict.overall }) as unknown as Job;
  const jobs = vi.spyOn(api, "jobs").mockResolvedValue([]);
  await store.refreshJobs(); // the page knows the server's earlier jobs
  vi.spyOn(api, "runJob").mockResolvedValue(job("running"));
  vi.spyOn(api, "stale").mockRejectedValue(new Error("offline"));
  vi.spyOn(api, "recentAdd").mockResolvedValue(undefined as never);
  vi.spyOn(api, "fsList").mockRejectedValue(new Error("offline"));
  vi.spyOn(client, "load").mockResolvedValue({ document: result, claim: { status: "imported", current: false, credit: false, reasons: [] } } as never);
  useStore.setState({
    project: { path: project, name: "p", inputs: [], requirements: [], procedures: [] } as never,
    model: { key: "m", files: ["/work/a.step"], info: model(["@1:plug", "@1:boss"]), meshes: [] },
    rightTab: tab,
  });
  await store.startJob({ kind: "project_check", project: "/work/p.toml" });
  expect(useStore.getState().dockTab).toBe(blank.dockTab); // progress is in the Guide: the log does not cover the view
  jobs.mockResolvedValue([job("done")]);
  await store.refreshJobs();
  for (let i = 0; i < 60; i++) await Promise.resolve();
  return useStore.getState();
}
const passed = (d: EvidenceDoc): EvidenceDoc => ({ ...d, verdict: { ...d.verdict, overall: "PASS" }, findings: d.findings.map((f) => ({ ...f, verdict: "PASS" })) }) as EvidenceDoc;
const comparison = { headline: "", counts: {}, rows: [], parts: [], procedures: [], verified_fixes: [], unverified_resolutions: [] } as unknown as EvidenceDoc["comparison"];

describe("a finished check", () => {
  it("opens the finding that did not pass", async () => {
    const d = doc();
    const s = await run(d);
    expect([s.activeDocPath, s.rightTab, s.activeFindingId]).toEqual([d.source.path, "findings", d.findings[0].id]);
    expect(s.dockTab).toBe("motion");
  });
  it("selects nothing when everything passed", async () => {
    const s = await run(passed(doc()));
    expect([s.rightTab, s.activeFindingId]).toEqual(["findings", null]);
  });
  it("shows the comparison of a run with a baseline, beside a finding that still fails", async () => {
    const d = { ...doc(), comparison };
    const s = await run(d);
    expect([s.dockTab, s.activeFindingId]).toEqual(["compare", d.findings[0].id]);
  });
  it("leaves an open form where it is, and says that the check has finished", async () => {
    const s = await run(doc(), "editor");
    expect([s.rightTab, s.activeFindingId]).toEqual(["editor", null]);
    expect(s.toasts.some((t) => /finished — opened/.test(t.message))).toBe(true);
  });
  it("of another project is not opened", async () => {
    const s = await run(doc(), "guide", "/work/other.toml");
    expect([s.activeDocPath, s.rightTab]).toEqual([null, "guide"]);
  });
});
