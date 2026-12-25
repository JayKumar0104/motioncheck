/** Phase 17 (contract P7): an answer for another document, revision, motion, pose or model changes nothing on screen. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EvidenceDoc, Job, Measurement, Motion, ProbeSample } from "../contract";
import { api } from "../api";
import { client } from "../workflow/api";
import * as store from "./store";
import { doc, LID, LID_PROFILE, model, motion } from "../test/motionFixture";

vi.mock("../workflow/preflight", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../workflow/preflight")>()),
  previewRun: async () => true, // the run was confirmed
}));
const { useStore } = store;
const blank = useStore.getState();
const KEYS = ["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:rail", "@1:housing"];
const FAR = ["@1:lid", "@1:rail"];

/** Answers given by the test, when the test wants. */
function held<T>() {
  const waiting: { args: unknown[]; ok: (v: T) => void; fail: (e: Error) => void }[] = [];
  const fn = (...args: unknown[]) => new Promise<T>((ok, fail) => waiting.push({ args, ok, fail }));
  return { waiting, fn };
}
const settle = async () => {
  for (let i = 0; i < 12; i++) await Promise.resolve();
};
const loaded = (keys = KEYS, id = "model-1") => ({ key: id, files: ["/work/a.step"], info: model(keys, {}, id), meshes: [] });
const live = () => ({ stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() });

function open(...docs: EvidenceDoc[]): void {
  useStore.setState({
    docs,
    activeDocPath: docs[0].source.path,
    stale: Object.fromEntries(docs.map((d) => [d.source.path, live()])),
    model: loaded(),
  });
  store.selectFinding(docs[0].findings[0].id, { frame: false });
}
const dim = (a: string, b: string, distance_mm: number) =>
  ({ a: { solid: a }, b: { solid: b }, distance_mm, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 1], exact: true, posed: true, method: "exact" }) as unknown as Measurement;
const shown = () => {
  const s = useStore.getState();
  return { pose: s.poseMeasure?.status ?? null, dim: s.measurement?.distance_mm ?? null };
};
const twoPairs = (path?: string, sha?: string) => doc(motion({ limiting: { pair: FAR, profile: LID_PROFILE, at: 10, mm: 0 } }), path, sha);

beforeEach(() => {
  vi.spyOn(api, "stale").mockRejectedValue(new Error("offline"));
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

describe("measure at pose", () => {
  it("quick switching between the events: only the answer of the pose on screen is shown", async () => {
    const q = held<Measurement>();
    vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
    open(twoPairs());
    store.jumpFirstFailure();
    void store.measureAtPose();
    await settle();
    store.jumpWorst();
    void store.measureAtPose();
    await settle();
    expect(q.waiting.map((w) => (w.args[1] as { solid: string }).solid + (w.args[2] as { solid: string }).solid)).toEqual(["@1:plug@1:boss", "@1:lid@1:rail"]);
    q.waiting[0].ok(dim("@1:plug", "@1:boss", 0.295)); // late: asked at the first failure
    await settle();
    expect(shown()).toEqual({ pose: "running", dim: null });
    q.waiting[1].ok(dim("@1:lid", "@1:rail", 0));
    await settle();
    expect(shown()).toEqual({ pose: "done", dim: 0 });
  });
  it("a late error is not shown for the pose on screen", async () => {
    const q = held<Measurement>();
    vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
    open(twoPairs());
    store.jumpFirstFailure();
    void store.measureAtPose();
    await settle();
    store.jumpWorst();
    q.waiting[0].fail(new Error("no such pose"));
    await settle();
    expect(shown().pose).toBeNull();
  });
  it("going back to the same pose does not revive an answer asked before", async () => {
    const q = held<Measurement>();
    vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
    open(twoPairs());
    store.jumpFirstFailure();
    void store.measureAtPose();
    await settle();
    store.jumpWorst();
    store.jumpFirstFailure();
    void store.measureAtPose();
    await settle();
    q.waiting[0].ok(dim("@1:plug", "@1:boss", 9));
    await settle();
    expect(shown().dim).toBeNull();
    q.waiting[1].ok(dim("@1:plug", "@1:boss", 0.295));
    await settle();
    expect(shown()).toEqual({ pose: "done", dim: 0.295 });
  });
  it("an answer for a result that was reloaded with other bytes is dropped", async () => {
    const q = held<Measurement>();
    vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
    open(twoPairs());
    store.jumpFirstFailure();
    void store.measureAtPose();
    await settle();
    const again = twoPairs(undefined, "b".repeat(64)); // the same path, written by a new run
    useStore.setState({ docs: [again], stale: { [again.source.path]: live() } });
    q.waiting[0].ok(dim("@1:plug", "@1:boss", 0.295));
    await settle();
    expect(shown().dim).toBeNull();
  });
});

describe("probe", () => {
  const sample = (value: number, distance_mm: number): ProbeSample =>
    ({ value, distance_mm, pair: ["@1:lid", "@1:boss"], point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 0] }) as unknown as ProbeSample;
  const probesOf = () => Object.values(useStore.getState().probes);
  it("samples are not kept when the model changes while probing", async () => {
    const q = held<{ samples: ProbeSample[] }>();
    vi.spyOn(api, "probe").mockImplementation(q.fn as unknown as typeof api.probe);
    open(twoPairs());
    void store.runProbe(24);
    await settle();
    q.waiting[0].ok({ samples: [sample(0, 1)] });
    await settle();
    useStore.setState({ model: loaded(KEYS, "model-2") });
    q.waiting[1].ok({ samples: [sample(12, 7)] });
    await settle();
    expect(probesOf().flatMap((p) => p.samples)).toEqual([]);
    expect(probesOf()[0].status).toBe("error");
  });
  it("a new run's result under the same path does not inherit the old probe", async () => {
    vi.spyOn(api, "probe").mockResolvedValue({ samples: [sample(3, 0.7)] } as never);
    const old = twoPairs();
    open(old);
    await store.runProbe(12);
    const again = twoPairs(undefined, "b".repeat(64));
    useStore.setState({ docs: [again], stale: { [again.source.path]: live() } });
    const state = useStore.getState();
    expect(Object.keys(state.probes).length).toBe(1);
    // what the chart reads for the open document (rc3 filed probes under the path alone)
    const key = store.probeKey as unknown as (d: unknown, id: string) => string;
    const read = (d: unknown) => {
      try {
        return state.probes[key(d, again.motions[0].id)];
      } catch {
        return undefined; // the other version's argument
      }
    };
    for (const d of [again, again.source.path]) expect(read(d)).toBeUndefined();
  });
});

describe("a distance between two picked parts", () => {
  it("is dropped when the pose moves before the answer", async () => {
    const q = held<Measurement>();
    vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
    open(twoPairs());
    store.jumpFirstFailure();
    store.measureFrom({ solid: "@1:plug" });
    store.handlePick({ solid: "@1:boss", face_index: null, point_mm: null, button: 0, shift: false, ctrl: false, alt: false, meta: false, client: [0, 0] });
    await settle();
    expect(q.waiting.length).toBe(1);
    store.jumpWorst();
    q.waiting[0].ok(dim("@1:plug", "@1:boss", 0.295));
    await settle();
    expect(shown().dim).toBeNull();
    expect(useStore.getState().measuring).toBe(false);
  });
});

describe("models", () => {
  /** Answers of /api/model/load, one per asked file. */
  const loads = () => {
    const q = held<ReturnType<typeof model>>();
    vi.spyOn(api, "loadModel").mockImplementation(q.fn as unknown as typeof api.loadModel);
    vi.spyOn(api, "mesh").mockResolvedValue({ solids: [] } as never);
    return q;
  };
  const at = (file: string, id: string) => {
    const m = model(KEYS, {}, id);
    m.files[0] = { ...m.files[0], path: file, sha256: id.repeat(8).slice(0, 64) };
    return m;
  };
  it("a result that was left before its model arrived does not bring that model along", async () => {
    const q = loads();
    const [a, b] = [twoPairs(), twoPairs("/work/b.json", "b".repeat(64))];
    b.inputs = [{ ...b.inputs[0], file: "/work/late-b.step", sha256: "other" }];
    open(a, b);
    void store.setActiveDoc("/work/b.json");
    await settle();
    expect(q.waiting.length).toBe(1);
    void store.setActiveDoc(a.source.path);
    await settle();
    q.waiting[0].ok(at("/work/late-b.step", "model-b"));
    await settle();
    expect(useStore.getState().activeDocPath).toBe(a.source.path);
    expect(useStore.getState().model?.info.model_id).toBe("model-1");
  });
  it("of two revision views asked for, the last one stays", async () => {
    const q = loads();
    const side = (file: string) => ({ file: "/work/r.json", inputs: [{ slot: 1, file }] });
    const cmp = { before: side("/work/late-1.step"), after: side("/work/late-2.step"), headline: "", counts: {}, rows: [], parts: [], procedures: [], verified_fixes: [], unverified_resolutions: [] };
    open({ ...twoPairs(), comparison: cmp });
    const first = store.setRevisionView("before");
    await settle();
    const second = store.setRevisionView("after");
    await settle();
    expect(q.waiting.map((w) => (w.args[0] as string[])[0])).toEqual(["/work/late-1.step", "/work/late-2.step"]);
    q.waiting[1].ok(at("/work/late-2.step", "model-after"));
    await second;
    q.waiting[0].ok(at("/work/late-1.step", "model-before"));
    await first;
    const s = useStore.getState();
    expect([s.revisionView, s.model?.info.model_id, s.revisionLoading]).toEqual(["after", "model-after", false]);
  });
});

describe("files and faces", () => {
  it("the project opened last stays, whichever answer comes last", async () => {
    const q = held<unknown>();
    vi.spyOn(api, "project").mockImplementation(q.fn as unknown as typeof api.project);
    vi.spyOn(api, "recentAdd").mockResolvedValue(undefined as never);
    const project = (name: string) => ({ path: `/work/${name}.toml`, name, inputs: [], checks: [] });
    const a = store.openProject("/work/a.toml");
    const b = store.openProject("/work/b.toml");
    q.waiting[1].ok(project("b"));
    await b;
    q.waiting[0].ok(project("a"));
    await a;
    expect(useStore.getState().project?.path).toBe("/work/b.toml");
  });
  describe("the newest result of a project that was just opened", () => {
    const setup = async () => {
      const latest = held<{ motioncheck: string[]; dfma: string[] }>();
      vi.spyOn(api, "latestResults").mockImplementation(latest.fn as unknown as typeof api.latestResults);
      vi.spyOn(api, "authoringDoc").mockResolvedValue({ path: "/work/a.toml", checks: [], procedures: [] } as never);
      vi.spyOn(api, "project").mockResolvedValue({ path: "/work/a.toml", name: "a", inputs: [], checks: [] } as never);
      vi.spyOn(api, "recentAdd").mockResolvedValue(undefined as never);
      vi.spyOn(client, "load").mockImplementation(((path: string) => {
        const d = twoPairs(path, path.length.toString().repeat(32).slice(0, 64));
        return Promise.resolve({ document: d, claim: { status: "imported", current: false, credit: false, reasons: [] } });
      }) as unknown as typeof client.load);
      useStore.setState({ model: loaded() });
      const { useAuthoring } = await import("../authoring/store"); // it opens the project's newest result
      useAuthoring.setState({ doc: null });
      await store.openProject("/work/a.toml");
      for (let i = 0; i < 5; i++) await settle();
      expect(latest.waiting.length).toBe(1);
      return latest;
    };
    it("is shown when nothing else was opened", async () => {
      const latest = await setup();
      latest.waiting[0].ok({ motioncheck: ["/work/newest.json"], dfma: [] });
      await vi.waitFor(() => expect(useStore.getState().activeDocPath).toBe("/work/newest.json"));
    });
    it("does not replace a result the user opened meanwhile", async () => {
      const latest = await setup();
      await store.openEvidence("/work/chosen.json");
      expect(useStore.getState().activeDocPath).toBe("/work/chosen.json");
      latest.waiting[0].ok({ motioncheck: ["/work/newest.json"], dfma: [] });
      await new Promise((r) => setTimeout(r, 30));
      expect(useStore.getState().activeDocPath).toBe("/work/chosen.json");
    });
    it("of two projects opened in the editor, the last one stays, and a result opened meanwhile too", async () => {
      const latest = await setup();
      const docs = held<unknown>();
      vi.spyOn(api, "authoringDoc").mockImplementation(docs.fn as unknown as typeof api.authoringDoc);
      vi.spyOn(api, "project").mockImplementation(((path: string) => Promise.resolve({ path, name: path, inputs: [], checks: [] })) as unknown as typeof api.project);
      const { openAuthoring, useAuthoring } = await import("../authoring/store");
      const project = (path: string) => ({ path, checks: [], procedures: [], parts: {}, inputs: [], groups: [] });
      const b = openAuthoring("/work/b.toml");
      const c = openAuthoring("/work/c.toml");
      docs.waiting[1].ok(project("/work/c.toml"));
      await c;
      docs.waiting[0].ok(project("/work/b.toml"));
      await b;
      for (let i = 0; i < 5; i++) await settle();
      expect([useAuthoring.getState().doc?.path, useStore.getState().project?.path]).toEqual(["/work/c.toml", "/work/c.toml"]);
      expect(latest.waiting.map((w) => w.args[0])).toEqual(["/work/a.toml", "/work/c.toml"]);
      expect(useAuthoring.getState().loading).toBe(false);
    });
    it("does not replace a result that is still being opened", async () => {
      const latest = await setup();
      const slow = held<unknown>();
      vi.spyOn(client, "load").mockImplementation(slow.fn as unknown as typeof client.load);
      const chosen = store.openEvidence("/work/chosen.json");
      await settle();
      latest.waiting[0].ok({ motioncheck: ["/work/newest.json"], dfma: [] });
      await new Promise((r) => setTimeout(r, 30));
      expect(slow.waiting.map((w) => w.args[0])).toEqual(["/work/chosen.json"]);
      slow.waiting[0].ok({ document: twoPairs("/work/chosen.json"), claim: { status: "imported", current: false, credit: false, reasons: [] } });
      await chosen;
      expect(useStore.getState().activeDocPath).toBe("/work/chosen.json");
    });
  });
  it("a face error of a model that is gone is not shown for the new one", async () => {
    const q = held<never>();
    vi.spyOn(api, "face").mockImplementation(q.fn as unknown as typeof api.face);
    open(twoPairs());
    void store.loadFaceInfo("@1:boss", 1);
    await settle();
    useStore.setState({ model: loaded(KEYS, "model-2"), faceInfo: {} });
    q.waiting[0].fail(new Error("unknown model"));
    await settle();
    expect(useStore.getState().faceInfo).toEqual({});
  });
});

describe("jobs", () => {
  const job = (state: Job["state"], p: Partial<Job> = {}): Job =>
    ({ id: "j1", kind: "project_check", argv: [], cwd: "/work", started_at: 1, state, verdict: null, outputs: { result: "/work/new.json" }, log_tail: "",
      request: { kind: "project_check", project: "/work/a.toml" }, ...p }) as Job;
  it("a cancelled job opens nothing and leaves the result on screen as it is", async () => {
    vi.useFakeTimers();
    try {
      open(twoPairs());
      store.jumpWorst();
      const opened = vi.spyOn(client, "load").mockRejectedValue(new Error("must not be opened"));
      const run = vi.spyOn(api, "runJob").mockResolvedValue(job("running"));
      const jobs = vi.spyOn(api, "jobs").mockResolvedValue([job("running")]);
      await store.startJob({ kind: "project_check", project: "/work/a.toml" });
      await vi.advanceTimersByTimeAsync(1500);
      expect(run).toHaveBeenCalledOnce();
      const before = useStore.getState();
      expect(before.jobs.map((j) => j.state)).toEqual(["running"]);
      jobs.mockResolvedValue([job("cancelled")]);
      await vi.advanceTimersByTimeAsync(5000);
      const now = useStore.getState();
      expect(now.jobs.map((j) => [j.state, j.verdict])).toEqual([["cancelled", null]]);
      expect(opened).not.toHaveBeenCalled();
      expect([now.docs, now.activeDocPath, now.activeMotionId, now.motionValue, now.highlights, now.markers]).toEqual([
        before.docs, before.activeDocPath, before.activeMotionId, before.motionValue, before.highlights, before.markers,
      ]);
    } finally {
      vi.useRealTimers();
    }
  });
});

it("two motions with one pose do not share a measurement", async () => {
  const q = held<Measurement>();
  vi.spyOn(api, "measure").mockImplementation(q.fn as typeof api.measure);
  const d = twoPairs();
  const m2: Motion = { ...motion({ first: null, limiting: { pair: LID, profile: LID_PROFILE, at: 10, mm: 0 } }), id: "motion:service/insert", finding_id: "operation:service/insert" };
  d.motions.push(m2);
  d.findings.push({ ...d.findings[0], id: "operation:service/insert", operation: "insert", motion_id: m2.id, verdict: "PASS" });
  open(d);
  store.jumpWorst();
  void store.measureAtPose();
  await settle();
  store.selectFinding("operation:service/insert", { frame: false });
  expect(useStore.getState().motionValue).toBe(10);
  q.waiting[0].ok(dim("@1:lid", "@1:rail", 0));
  await settle();
  expect(shown()).toEqual({ pose: null, dim: null });
});
