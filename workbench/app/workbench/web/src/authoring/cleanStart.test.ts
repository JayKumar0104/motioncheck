/** Phase 19, found by a first user: a new project from an own file opened under the sample's FAIL, with the own parts invisible and the plot of the sample; and
 * "Export report" printed another result (PASS) than the one on the screen (FAIL). */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import type { EvidenceDoc } from "../contract";
import * as store from "../store/store";
import { doc, model, motion } from "../test/motionFixture";
import { FORMS } from "./forms";
import { createProject, exportReport, useAuthoring } from "./store";
import type { PartRef } from "./types";

const { useStore } = store;
const blank = useStore.getState(), blankAuthoring = useAuthoring.getState();
const OLD = "/work/sample/sample.toml", NEW = "/work/mine/mine.toml", MINE = "/work/mine/inputs/mine.step";
const KEYS = ["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:housing"], OWN = ["@1:case", "@1:tray_x", "@1:cap", "@1:bar", "@1:board"];
const settle = async () => { for (let i = 0; i < 60; i++) await Promise.resolve(); await new Promise((r) => setTimeout(r, 0)); for (let i = 0; i < 60; i++) await Promise.resolve(); };
const authored = (path: string, file: string) => ({ path, sha256: "s", text: "", name: path === NEW ? "mine" : "sample", inputs: [{ role: "a", declared: file, file, exists: true }], parts: [], groups: [], states: [], procedures: [], checks: [], preserved: [], parse_error: null, dfma: null });
const summary = (path: string, file: string) => ({ path, name: path === NEW ? "mine" : "sample", inputs: [{ role: "a", file, exists: true }], requirements: [], procedures: [] });
const FILE: Record<string, string> = { [NEW]: MINE, [OLD]: "/work/a.step" };
const resultOf = (project: string): EvidenceDoc => ({ ...doc(motion()), project: { name: "sample", file: project } }) as unknown as EvidenceDoc;
/** The sample with its failed result, as a user leaves it: a finding on screen, a part hidden, one faded, one selected, a cut, the fading switched off. */
function sample(d = resultOf(OLD)) {
  useStore.setState({
    project: summary(OLD, "/work/a.step") as never, docs: [d], activeDocPath: d.source.path, stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() } },
    model: { key: "old", files: ["/work/a.step"], info: model(KEYS, {}, "old"), meshes: [] }, viewerStatus: "ready",
  });
  useAuthoring.setState({ doc: authored(OLD, "/work/a.step") as never });
  store.selectFinding(d.findings[0].id, { frame: false });
  useStore.setState({ hidden: { "@1:lid": true }, opacity: { "@1:tray": 0.3 }, scene: { id: "assembled", present: KEYS, removed: [], posed: [] } as never, ghostOthers: false, section: { ...useStore.getState().section, enabled: true }, runOptions: { inputs: { a: "/work/b.step" }, baseline: d.source.path, no_tolerance: true } });
}
const clean = () => {
  const s = useStore.getState();
  return {
    project: s.project?.path, files: s.model?.files, parts: s.model?.info.solids.map((x) => x.key), docs: s.docs.length, shown: s.activeDocPath, finding: s.activeFindingId, plot: s.activeMotionId, stage: s.scene,
    hidden: [...store.effectiveHidden(s)], faded: Object.keys(s.opacity), only: s.isolated, selected: s.selection.solids, cut: s.section.enabled, fades: s.ghostOthers, next: s.runOptions,
  };
};
const START = { project: NEW, files: [MINE], parts: OWN, docs: 0, shown: null, finding: null, plot: null, stage: null, hidden: [], faded: [], only: null, selected: [], cut: false, fades: true, next: { inputs: {}, baseline: null, no_tolerance: false } };
beforeEach(() => {
  vi.stubGlobal("window", { open: () => null, confirm: () => true });
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(api, "stale").mockRejectedValue(new Error("offline"));
  vi.spyOn(api, "latestResults").mockResolvedValue({ motioncheck: [], dfma: [] } as never);
  vi.spyOn(api, "project").mockImplementation((async (p: string) => summary(p, FILE[p])) as never);
  vi.spyOn(api, "authoringDoc").mockImplementation((async (p: string) => authored(p, FILE[p])) as never);
  vi.spyOn(api, "authoringNew").mockResolvedValue(authored(NEW, MINE) as never);
  vi.spyOn(api, "loadModel").mockImplementation((async (f: string[]) => model(f[0] === MINE ? OWN : KEYS, {}, f[0])) as never);
  vi.spyOn(api, "mesh").mockResolvedValue({ solids: [] } as never);
  vi.spyOn(api, "recentAdd").mockResolvedValue(undefined as never);
});
afterEach(() => {
  useStore.setState(blank, true);
  useAuthoring.setState(blankAuthoring, true);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("the sample is open with its failed result: a new project from an own file has nothing of it", async () => {
  sample();
  await createProject("/work/mine", "mine", [MINE]);
  await settle();
  expect(clean()).toEqual(START);
  expect(useAuthoring.getState().doc?.path).toBe(NEW);
});
it("a result file is open without its project: a new project has nothing of it", async () => {
  sample(resultOf("/elsewhere/p.toml"));
  useStore.setState({ project: null });
  useAuthoring.setState({ doc: null });
  await createProject("/work/mine", "mine", [MINE]);
  await settle();
  expect(clean()).toEqual(START);
});
it("a failed project is open: another project that is opened has nothing of it", async () => {
  sample();
  await store.openProject(NEW);
  await settle();
  expect(clean()).toEqual(START);
});
it("an answer for the former document that is still on its way changes nothing in the new project", async () => {
  sample();
  let late: (d: EvidenceDoc) => void = () => undefined;
  vi.spyOn(api, "evidence").mockReturnValue(new Promise((ok) => (late = ok as never)) as never);
  void store.openEvidence("/work/late.json");
  await createProject("/work/mine", "mine", [MINE]);
  late(resultOf(OLD));
  await settle();
  expect(clean()).toEqual(START);
});
it("a result of the very project that is opened stays on the screen", async () => {
  const d = resultOf(NEW);
  sample(d);
  useStore.setState({ project: null, ghostOthers: true });
  await store.openProject(NEW);
  await settle();
  expect(useStore.getState().activeDocPath).toBe(d.source.path);
});

const written = () => vi.spyOn(api, "reportBundle").mockResolvedValue({ path: "/work/r.html" } as never);
it.each([["current", false], ["stale", true], ["revision", true]])("Export report takes the result on the screen, with its hash (%s)", async (status, historical) => {
  sample();
  const d = useStore.getState().docs[0];
  useStore.setState({ stale: { [d.source.path]: { stale: status !== "current", reasons: [], assessment: { status } as never, checkedAt: Date.now() } } });
  const asked = written();
  await exportReport();
  await settle();
  expect(asked).toHaveBeenCalledTimes(1);
  expect(asked.mock.calls[0][0]).toMatchObject({ project: OLD, result: d.source.path, result_sha256: d.source.sha256 });
  if (historical) expect((asked.mock.calls[0][0] as { historical?: boolean }).historical).toBe(true);
});
it("without a result on the screen none is chosen for the user", async () => {
  sample();
  useStore.setState({ docs: [], activeDocPath: null });
  const asked = written();
  await exportReport();
  expect(asked).not.toHaveBeenCalled();
  expect(useStore.getState().toasts.map((t) => t.message).join()).toMatch(/no result on the screen/i);
});
it("a typed name becomes an allowed one by itself, and never one that is taken", async () => {
  const { freeName, groupName } = await import("./store");
  expect(["Service tray", "  PCB & Größe 2 ", "3rd party", "ok_name", "", "--"].map(groupName)).toEqual(["service_tray", "pcb_gro_e_2", "g_3rd_party", "ok_name", "", ""]);
  expect(freeName("tray", ["tray", "tray_2"])).toBe("tray_3");
});
/** A project of the own file whose groups and named parts are kept like the server keeps them. */
async function withForm() {
  const a = await import("./store");
  type G = { name: string; members: string[]; basis: string | null; used_by: string[] };
  const kept = { ...authored(NEW, MINE), groups: [] as G[], parts: OWN.map((k) => ({ alias: k.slice(3), input: "a", select: [k], many: false })) };
  const now = () => JSON.parse(JSON.stringify(kept)) as never;
  await createProject("/work/mine", "mine", [MINE]);
  await settle();
  vi.spyOn(api, "authoringDoc").mockImplementation((async () => now()) as never);
  const apply = vi.spyOn(api, "authoringApply").mockImplementation((async (req: { action: { op: string; name: string; members: ({ solid: string } | { alias: string })[]; basis: string | null; replace: string | null } }) => {
    if (req.action.op === "put_group") {
      const g = { name: req.action.name, basis: req.action.basis, used_by: kept.groups.find((x) => x.name === req.action.name)?.used_by ?? [], members: req.action.members.map((m) => ("solid" in m ? m.solid.slice(3) : m.alias)) };
      kept.groups = [...kept.groups.filter((x) => x.name !== g.name), g];
    }
    return { document: now(), removed: [] };
  }) as never);
  const info = useStore.getState().model!.info;
  useStore.setState((s) => ({ model: { ...s.model!, info: { ...info, root: { ...info.root!, children: OWN.map((k) => ({ ...info.root!, id: k, key: k, label: k.slice(3), selector: k, solids: [k], children: [] })) } } as never } })); // named parts are found by their selector
  const have = (groups: G[]) => ((kept.groups = groups), useAuthoring.setState({ doc: now() }));
  have([]);
  a.startNew("move");
  const ed = () => useAuthoring.getState().editor!;
  return {
    ...a, ed, kept, have, apply,
    put: (role: string, r: PartRef) => a.choosePart(role, r),
    moving: () => ed().spec.parts.moving,
    asked: () => { const q = a.openQuestion(ed()); return q ? a.answersTo(q, FORMS.move.roles.find((r) => r.key === q.role)!).map((x) => x.label) : null; },
    /** what really moves, solid by solid */
    solids: () => (ed().spec.parts.moving as PartRef[]).flatMap(a.solidsOfRef),
  };
}
const CASE = { solid: "@1:case" }, TRAY = { solid: "@1:tray_x" }, CAP = { solid: "@1:cap" }, BAR = { solid: "@1:bar" }, BOARD = { solid: "@1:board" };

it("part, then part: asked, in the list and in the view; every answer does what it says", async () => {
  const t = await withForm();
  t.put("moving", CAP);
  t.put("moving", CAP); // the same one: nothing to ask
  expect([t.moving(), t.asked()]).toEqual([[CAP], null]);
  expect(t.resolveStar(t.ed(), useAuthoring.getState().doc!, OWN.map((key) => ({ key })), "obstacles")!.keys).toEqual(OWN.filter((k) => k !== "@1:cap")); // "every other part" is right before the form is complete, too
  t.put("moving", BOARD); // the list
  expect([t.moving(), t.asked()]).toEqual([[CAP], ["Move both together", "Move only board", "Keep cap"]]);
  await t.answerSecond("keep");
  expect([t.moving(), t.asked()]).toEqual([[CAP], null]);
  t.beginPick({ kind: "part", role: "moving", multi: false }, "Moving part"); // the view
  useStore.getState().pickRequest!.onPick({ solid: "@1:board" } as never);
  await settle();
  expect([t.moving(), t.asked()?.length]).toEqual([[CAP], 3]);
  await t.answerSecond("only");
  expect([t.moving(), t.asked()]).toEqual([[BOARD], null]);
  t.put("moving", CAP);
  await t.answerSecond("together", "one unit");
  expect(t.apply.mock.calls.at(-1)![0].action).toMatchObject({ op: "put_group", name: "board_group", members: [BOARD, CAP], basis: "one unit", replace: null });
  expect([t.moving(), t.solids(), t.asked()]).toEqual([[{ group: "board_group" }], ["@1:board", "@1:cap"], null]);
});
it("group, then part (second cold user, 1: the module alone passed on the faulty file): the group is never replaced in silence, and the third part joins it", async () => {
  const t = await withForm();
  t.put("moving", TRAY);
  t.put("moving", CAP);
  await t.answerSecond("together", "soldered");
  t.put("moving", BOARD); // the module
  expect(t.solids()).toEqual(["@1:tray_x", "@1:cap"]); // nothing has changed yet
  expect(t.asked()).toEqual(["Add it to the group", "Move only this part", "Keep the group"]);
  expect(t.resolveStar(t.ed(), useAuthoring.getState().doc!, OWN.map((key) => ({ key })), "obstacles")!.keys.length).toBe(3); // five parts, two of them move in the group: also while the form is incomplete
  await t.answerSecond("keep");
  expect(t.solids()).toEqual(["@1:tray_x", "@1:cap"]);
  t.put("moving", BOARD);
  await t.answerSecond("together");
  expect([t.moving(), t.solids()]).toEqual([[{ group: "tray_x_group" }], ["@1:tray_x", "@1:cap", "@1:board"]]);
  expect(t.kept.groups).toMatchObject([{ name: "tray_x_group", members: ["tray_x", "cap", "board"], basis: "soldered" }]); // the same group, its reason kept
  t.put("moving", CAP); // it is in there: said, and nothing asked
  expect([t.asked(), t.solids().length, useStore.getState().toasts.at(-1)?.message]).toEqual([null, 3, "cap is in the group tray_x_group already"]);
  t.put("moving", BAR);
  await t.answerSecond("only");
  expect(t.solids()).toEqual(["@1:bar"]);
});
it("a group that is changed while a form uses it: the form names its parts anew, and so does the preview", async () => {
  const t = await withForm();
  t.put("moving", TRAY);
  t.put("moving", CAP);
  await t.answerSecond("together");
  await settle();
  const previews = () => t.apply.mock.calls.filter(([r]) => !(r as { commit?: boolean }).commit).length, before = previews();
  await t.putGroup("tray_x_group", [TRAY, CAP, BOARD], null, "tray_x_group"); // "Change its parts…"
  await new Promise((r) => setTimeout(r, 5));
  await settle();
  expect(t.solids()).toEqual(["@1:tray_x", "@1:cap", "@1:board"]);
  expect(previews()).toBeGreaterThan(before);
});
it("a preview that was asked for while the project was being saved is asked for again", async () => {
  const t = await withForm();
  await settle();
  let n = 0;
  t.apply.mockImplementation((async () => {
    if (++n > 1) return { document: null, removed: [], roles: { moving: ["@1:cap"] } };
    useAuthoring.setState((s) => ({ doc: { ...s.doc!, sha256: "newer" } }) as never); // saved meanwhile
    throw new ApiError("conflict", "the project changed", 409);
  }) as never);
  t.schedulePreview(0);
  await new Promise((r) => setTimeout(r, 5));
  await settle();
  expect([n, t.ed().error, t.ed().preview?.roles?.moving]).toEqual([2, null, ["@1:cap"]]);
});
it("a group that another check uses stays as it is: the new part goes into a new group", async () => {
  const t = await withForm();
  t.have([{ name: "tray", members: ["tray_x", "cap"], basis: null, used_by: ["operation:checks/other"] }]);
  t.put("moving", { group: "tray" });
  t.put("moving", BOARD);
  expect(t.groupPlan(t.openQuestion(t.ed())!, t.ed().replace)).toMatchObject({ name: "tray_2", replace: null, keepsFor: ["other"] });
  await t.answerSecond("together");
  expect(t.kept.groups.map((g) => [g.name, g.members])).toEqual([["tray", ["tray_x", "cap"]], ["tray_2", ["tray_x", "cap", "board"]]]);
  expect(t.solids()).toEqual(["@1:tray_x", "@1:cap", "@1:board"]);
});
it("part, then group, and group, then group: asked as well", async () => {
  const t = await withForm();
  t.have([{ name: "tray", members: ["tray_x", "cap"], basis: null, used_by: [] }, { name: "lid", members: ["bar", "case"], basis: null, used_by: [] }]);
  t.put("moving", BOARD);
  t.put("moving", { group: "tray" });
  expect([t.moving(), t.asked()]).toEqual([[BOARD], ["Add board to the group", "Move only the group tray", "Keep board"]]);
  await t.answerSecond("together");
  expect(t.solids().sort()).toEqual(["@1:board", "@1:cap", "@1:tray_x"]);
  t.put("moving", { group: "lid" });
  expect(t.asked()).toEqual(["Move both groups together", "Move only the group lid", "Keep the group"]);
  expect(t.solids().length).toBe(3);
  await t.answerSecond("together");
  expect([t.solids().length, t.kept.groups.map((g) => [g.name, g.members.length]).sort()]).toEqual([5, [["lid", 2], ["tray", 3], ["tray_2", 5]]]); // both old ones stay
});
it("one is taken away: the question about it goes, too; a place without groups asks like any other", async () => {
  const t = await withForm();
  t.put("moving", CAP);
  t.put("moving", BOARD);
  t.updateSpec((s) => void (s.parts.moving = [])); // the x of the chip
  expect(t.asked()).toBeNull();
  expect(await t.answerSecond("together")).toBe(false);
  t.put("moving", BOARD);
  expect([t.moving(), t.asked()]).toEqual([[BOARD], null]);
  t.put("stop", CAP);
  t.put("stop", BAR);
  expect([t.ed().spec.parts.stop, t.asked()]).toEqual([[CAP], ["Take only bar", "Keep cap"]]);
});
it("a part of a group that is not in the open model is named, never left out of the count in silence", async () => {
  const t = await withForm();
  t.have([{ name: "tray", members: ["tray_x", "gone"], basis: null, used_by: [] }]);
  expect([t.solidsOfRef({ group: "tray" }), t.missingOf({ group: "tray" })]).toEqual([["@1:tray_x"], ["gone"]]);
});
it("what it is checked against: every other part is never narrowed to one in silence, and a list only grows", async () => {
  const t = await withForm();
  expect(t.ed().spec.parts.obstacles).toBe("*");
  t.put("obstacles", CASE);
  expect([t.ed().spec.parts.obstacles, t.asked()]).toEqual(["*", ["Keep every other part", "Only against case"]]);
  await t.answerSecond("keep");
  expect(t.ed().spec.parts.obstacles).toBe("*");
  t.put("obstacles", CASE);
  await t.answerSecond("only");
  t.put("obstacles", BAR);
  t.put("obstacles", CASE);
  expect([t.ed().spec.parts.obstacles, t.asked()]).toEqual([[CASE, BAR], null]);
  // a gap at rest is about two parts that the user names: taken at once, and the form says how many of the others that is
  t.startNew("clearance");
  t.put("parts", CAP);
  t.put("against", BAR);
  expect([t.ed().spec.parts.against, t.openQuestion(t.ed())]).toEqual([[BAR], null]);
  expect(t.resolveStar(t.ed(), useAuthoring.getState().doc!, OWN.map((key) => ({ key })), "against")!.keys.length).toBe(4);
});
/** Second cold user, 3: the gateway stood in the view, and "FAIL current" of the sensor cartridge above it. */
it("a STEP file that is not the project's own never comes under its verdict: the user is asked, and until then nothing changes", async () => {
  sample();
  const before = useStore.getState();
  await store.openStep([MINE]);
  const s = useStore.getState();
  expect([s.stepChoice, s.model === before.model, s.activeDocPath, s.project?.path]).toEqual([[MINE], true, before.activeDocPath, OLD]);
  expect(api.loadModel).not.toHaveBeenCalled();
});
it("opened by itself it leaves the project: no check, no verdict and no plot of the other design stays", async () => {
  sample();
  await store.openStep([MINE], { alone: true });
  await settle();
  expect(clean()).toEqual({ ...START, project: undefined });
  expect(useStore.getState().stepChoice).toBeNull();
});
it("the project's own file is read again without a question; a trial's verdict does not stand beside it", async () => {
  sample({ ...resultOf(OLD), inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "b" }] } as never);
  await store.openStep(["/work/a.step"]);
  await settle();
  expect([useStore.getState().stepChoice, useStore.getState().activeDocPath, useStore.getState().project?.path]).toEqual([null, null, OLD]);
});
it("the verdict and the model: they fit, or the verdict is not shown", () => {
  sample();
  const s = () => useStore.getState(), doc = s().docs[0];
  const inputs = s().model!.info.files.map((f) => ({ slot: f.slot, role: "a", file: f.path, sha256: f.sha256 }));
  useStore.setState({ docs: [{ ...doc, inputs }] });
  expect(store.viewFits(s())).toBe(true);
  useStore.setState({ model: { ...s().model!, info: { ...s().model!.info, files: [{ ...s().model!.info.files[0], sha256: "f".repeat(64) }] } } as never });
  expect(store.viewFits(s())).toBe(false);
  // a run that holds a comparison is bound to its own files like every other: until Phase 19 it passed for any model
  const cmp = { before: { inputs: [{ file: "/w/nov.step" }] }, after: { inputs: [{ file: "/work/a.step" }] }, rows: [], parts: [] };
  useStore.setState({ docs: [{ ...doc, inputs, comparison: cmp as never }] });
  expect(store.viewFits(s())).toBe(false);
  useStore.setState({ model: { ...s().model!, info: { ...s().model!.info, files: [{ ...s().model!.info.files[0], sha256: inputs[0].sha256 }] } } as never });
  expect(store.viewFits(s())).toBe(true);
  useStore.setState({ model: null });
  expect(store.viewFits(s())).toBe(true); // nothing in the view, nothing beside the verdict
});
it("a trial is taken over in one press: the file, then the run, compared with the last result of another file (second cold user, 2 and 5)", async () => {
  const { takeOverAndRun } = await import("./store");
  sample({ ...resultOf(OLD), inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "dec" }] } as never);
  const path = useStore.getState().activeDocPath!;
  useStore.setState((s) => ({ stale: { [path]: { ...s.stale[path], assessment: { status: "revision", reasons: [] } } } }) as never);
  vi.spyOn(api, "deliveries").mockResolvedValue({ deliveries: [{ result: path, files: [{ role: "a", name: "b.step", sha256: "dec" }] }, { result: "/work/sample/results/nov.json", files: [{ role: "a", name: "a.step", sha256: "nov" }] }] } as never);
  const apply = vi.spyOn(api, "authoringApply").mockResolvedValue({ document: authored(OLD, "/work/a.step"), removed: [] } as never);
  useStore.setState({ laterTrial: { project: OLD, path: "/x.json", file: "b.step", verdict: "PASS" } });
  void takeOverAndRun(); // the run itself waits for the preflight, which is not on this stage
  await settle();
  await settle();
  expect(apply.mock.calls[0][0].action).toEqual({ op: "set_input", role: "a", path: "/mail/b.step" });
  const opts = useStore.getState().runOptions;
  expect([opts.inputs, opts.baseline]).toEqual([{}, "/work/sample/results/nov.json"]);
  expect(useStore.getState().laterTrial).toBeNull(); // it was named as "a later file" beside its own PASS (picture 45)
});
it("the report of a trial is asked about first; every other result is reported at once", async () => {
  const bundle = vi.spyOn(api, "reportBundle").mockRejectedValue(new Error("enough"));
  sample({ ...resultOf(OLD), inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "dec" }] } as never);
  const path = useStore.getState().activeDocPath!;
  useStore.setState((s) => ({ stale: { [path]: { ...s.stale[path], assessment: { status: "revision", reasons: [] } } } }) as never);
  await exportReport();
  expect([useStore.getState().trialExport, bundle.mock.calls.length]).toEqual([true, 0]);
  await exportReport(true);
  expect(bundle.mock.calls[0][0]).toMatchObject({ result: path, historical: true });
});
it("measuring: the same part twice is refused with a word, and the first pick stays", () => {
  sample();
  store.toggleMeasureMode(true);
  store.addMeasurePick({ solid: "@1:lid" });
  store.addMeasurePick({ solid: "@1:lid" });
  expect(useStore.getState().measurePicks).toEqual([{ solid: "@1:lid" }]);
  expect(useStore.getState().toasts.at(-1)?.message).toMatch(/same part again/);
});
