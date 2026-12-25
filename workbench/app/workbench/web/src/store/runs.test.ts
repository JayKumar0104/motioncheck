/** Phase 19, browser review B4 and B10: a run belongs to its project. The bar of another project does not show it as its own, it can be cancelled only where it is
 * said whose it is, and a run whose server ended is called lost. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import type { Job, JobRequest } from "../contract";
import { cancelJob, dismissEndedRun, refreshJobs, startJob, useStore } from "./index";
vi.mock("../workflow/preflight", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  previewRun: async () => true, // the run was confirmed
}));
import { forgetRuns, otherRun, ownRun, projectOf, runName, unfinishedOthers } from "./runs";

const A = "/work/G13_plates/G13_plates.toml", B = "/work/latch/latch.toml";
let n = 0;
const job = (project: string | null, over: Partial<Job> = {}): Job =>
  ({ id: `j${++n}`, kind: project ? "project_check" : "compare", argv: [], cwd: "/", started_at: n, state: "running", outputs: { result: `/work/out/${n}.json` }, log_tail: "",
    request: project ? { kind: "project_check", project } : { kind: "compare", before: "/a.json", after: "/b.json" }, ...over }) as Job;
const open = (path: string | null) => useStore.setState({ project: path ? ({ path, name: null, inputs: [], input_sha256: {} } as never) : null });
const said = () => useStore.getState().toasts.map((t) => t.message).join(" | ");
const settle = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };
let kept: Map<string, string>, list: Job[];
beforeEach(() => {
  vi.useFakeTimers();
  kept = new Map();
  vi.stubGlobal("sessionStorage", { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) });
  list = [];
  vi.spyOn(api, "jobs").mockImplementation(async () => list);
  vi.spyOn(api, "fsList").mockResolvedValue({ entries: [] } as never);
  useStore.setState({ jobs: [], toasts: [], endedRuns: [], connection: "ok", docs: [], activeDocPath: null });
});
afterEach(() => { forgetRuns(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); open(null); });

describe("whose run it is", () => {
  it("is the open project's own only when the run names that project", () => {
    const a = job(A), jobs = [a, job(null)];
    expect(ownRun({ jobs, project: { path: A } })).toBe(a);
    expect(ownRun({ jobs, project: { path: B } })).toBeUndefined();
    expect(ownRun({ jobs, project: null })).toBeUndefined();
    expect([otherRun({ jobs, project: { path: B } }), otherRun({ jobs, project: { path: A } })]).toEqual([a, undefined]);
  });
  it("prefers the own run however the list is ordered, and counts the others", () => {
    const jobs = [job(A), job(B), job(A, { state: "done" }), job("/work/c/c.toml", { state: "queued" })];
    expect(ownRun({ jobs, project: { path: B } })).toBe(jobs[1]);
    expect(unfinishedOthers({ jobs, project: { path: B } })).toBe(2);
  });
  it("a trial belongs to its project, a comparison names none", () => {
    expect(projectOf(job(A, { request: { kind: "project_check", project: A, inputs: { rod: "/x.step" }, baseline: "/b.json" } }))).toBe(A);
    expect(projectOf(job(null, { kind: "compare" }))).toBeNull();
    expect(runName(job(A))).toBe("G13_plates");
  });
});

describe("a run that ends while another project is open", () => {
  const start = async (req: JobRequest, j: Job) => {
    vi.spyOn(api, "runJob").mockResolvedValue(j);
    await startJob(req);
    await settle();
  };
  it("opens nothing of a comparison that was started in the former project, and says whose it was", async () => {
    open(A);
    const c = job(null, { kind: "compare" }), load = vi.spyOn(api, "fsList");
    await start(c.request!, c);
    open(B);
    list = [{ ...c, state: "done", verdict: "PASS" }];
    await refreshJobs();
    await settle();
    expect(useStore.getState().docs).toEqual([]);
    expect(useStore.getState().activeDocPath).toBeNull();
    expect(said()).toMatch(/compare finished for G13_plates\.toml, not the open project/);
    load.mockRestore();
  });
  it("names the project of a run that was cancelled or ended in an error", async () => {
    open(A);
    const ids: Job[] = [job(A), job(A)];
    useStore.setState({ jobs: ids });
    vi.spyOn(api, "cancelJob").mockResolvedValue({ ...ids[0], state: "cancelled" });
    open(B);
    await cancelJob(ids[0].id);
    expect(useStore.getState().log.at(-1)?.message).toMatch(/G13_plates/);
  });
});

describe("a run whose server ended", () => {
  const after = async (jobs: Job[]) => { list = jobs; await refreshJobs(); await settle(); };
  const ends = () => useStore.getState().endedRuns.map((r) => [r.project, r.end]);
  it("is called lost once a server answers that does not know it, for its own project only", async () => {
    open(A);
    await after([job(A)]);
    expect(useStore.getState().endedRuns).toEqual([]);
    await after([]); // the new server
    expect(useStore.getState().endedRuns.map((r) => r.project)).toEqual([A]);
  });
  it("is looked for once, however often the list is asked for meanwhile", async () => {
    await after([job(A)]);
    const look = vi.spyOn(api, "fsList").mockReturnValue(new Promise(() => undefined));
    await after([]);
    await after([]);
    expect(look).toHaveBeenCalledTimes(1);
  });
  it("is remembered over the reload of the page, and until it is put away", async () => {
    await after([job(A)]);
    const tab = new Map(kept);
    useStore.setState({ jobs: [], endedRuns: [] });
    kept = tab;
    await after([]);
    expect(useStore.getState().endedRuns).toHaveLength(1);
    useStore.setState({ endedRuns: [] });
    await after([]); // another reload: still not read by anybody
    expect(useStore.getState().endedRuns).toHaveLength(1);
    dismissEndedRun(A);
    await after([]);
    expect(useStore.getState().endedRuns).toEqual([]);
  });
  it("is remembered from its start on: the server can end before its list is asked for once", async () => {
    const j = job(A);
    vi.spyOn(api, "runJob").mockResolvedValue(j);
    await startJob(j.request!);
    await settle();
    expect(api.jobs).not.toHaveBeenCalled();
    await after([]); // the new server
    expect(ends()).toEqual([[A, "lost"]]);
  });
  it("a list that was asked for before the run was started says nothing about it", async () => {
    let answer: (jobs: Job[]) => void = () => undefined;
    vi.spyOn(api, "jobs").mockReturnValueOnce(new Promise((f) => { answer = f; }));
    const early = refreshJobs(), j = job(A);
    vi.spyOn(api, "runJob").mockResolvedValue(j);
    await startJob(j.request!);
    answer([]);
    await early;
    await settle();
    expect(ends()).toEqual([]);
    await after([]); // asked for afterwards: this server does not know the run
    expect(ends()).toEqual([[A, "lost"]]);
  });
  it("is not called lost when its result is there: it was finished, and its result is named", async () => {
    const j = job(A, { outputs: { result: "/work/G13_plates/results/r.json" } });
    await after([j]);
    vi.spyOn(api, "fsList").mockResolvedValue({ entries: [{ path: "/work/G13_plates/results/r.json", name: "r.json", kind: "json" }] } as never);
    await after([]);
    expect(ends()).toEqual([[A, "finished"]]);
    expect(useStore.getState().endedRuns[0].result).toBe("/work/G13_plates/results/r.json");
    dismissEndedRun(A);
    await after([]);
    expect(ends()).toEqual([]);
  });
  it("is lost when the folder of its result was never made, and unsettled while nobody can look into it", async () => {
    await after([job(A)]);
    const look = vi.spyOn(api, "fsList").mockRejectedValue(new ApiError("network", "not reachable", 0)); // the server ended once more
    await after([]);
    expect(ends()).toEqual([]);
    look.mockRejectedValue(new ApiError("not_found", "no such file or folder", 404));
    await after([]);
    expect(ends()).toEqual([[A, "lost"]]);
  });
  it("is not called lost while no server answers, nor when it ended in sight", async () => {
    const j = job(A);
    await after([j]);
    vi.spyOn(api, "jobs").mockRejectedValue(new Error("offline"));
    await refreshJobs();
    expect(useStore.getState().endedRuns).toEqual([]);
    vi.spyOn(api, "jobs").mockResolvedValue([{ ...j, state: "cancelled" }]);
    await refreshJobs();
    vi.spyOn(api, "jobs").mockResolvedValue([]);
    await refreshJobs();
    await settle();
    expect(useStore.getState().endedRuns).toEqual([]);
  });
});
