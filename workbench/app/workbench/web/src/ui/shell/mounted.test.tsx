/** Phase 19: the window is mounted once and led through what a user does: nothing open, a file being read, a project, a run, a result, its places, the plot
 * closed, a comparison, a project without checks, everything closed. Tests that draw each state afresh (500 of them) did not see that the top bar called one
 * hook more as soon as something opened, and was gone. */
import { act, Profiler } from "react";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AuthoringDoc } from "../../authoring/types";
import { installDom, type MiniElement } from "../../test/miniDom";
import { doc, model, motion } from "../../test/motionFixture";
import { AFFIRMED, old } from "../../test/oldComparison";
import { plainComparison } from "../../workflow/compared";

const P = "/work/pod/pod.toml", STEP = "/work/a.step";
let root: Root | null = null;
let page: MiniElement;
const complaints: string[] = [];
/** how often React has drawn something: a view that draws itself without end shows here before it breaks */
let drawn = 0;
beforeEach(() => {
  complaints.length = 0;
  vi.spyOn(console, "error").mockImplementation((...a: unknown[]) => void complaints.push(a.map(String).join(" ").slice(0, 300)));
});
afterEach(async () => {
  if (root) await act(async () => root!.unmount());
  root = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const check = (id: string) => ({ ref: "r:" + id, container: "requirement", id, form: "clearance", title: id, summary: id, editable: true, spec: null });
const own = (checks = [check("a"), check("b")]) => ({ path: P, sha256: "0", text: "", name: "pod", inputs: [{ role: "a", declared: STEP, file: STEP, exists: true }], parts: [], groups: [], states: [], procedures: [], checks, preserved: [], parse_error: null, read_only: null, dfma: null }) as unknown as AuthoringDoc;

async function mount(w: number, h: number) {
  const document = installDom(vi.stubGlobal, w, h);
  vi.stubGlobal("fetch", () => new Promise(() => undefined)); // the server never answers: the test gives the states itself
  const [{ createRoot }, { Workbench }, store, { useAuthoring }] = await Promise.all([import("react-dom/client"), import("./Workbench"), import("../../store"), import("../../authoring/store")]);
  const start = [store.useStore.getInitialState(), useAuthoring.getInitialState()] as const;
  store.useStore.setState(start[0], true);
  useAuthoring.setState(start[1], true);
  const host = document.createElement("div");
  document.body.appendChild(host);
  page = document.body;
  await act(async () => {
    root = createRoot(host as unknown as Element);
    root.render(<Profiler id="window" onRender={() => void drawn++}><Workbench /></Profiler>);
  });
  const { useStore } = store;
  /** one step of the user, in the same mounted tree */
  const step = async (what: string, run: () => void) => {
    await act(async () => run());
    const text = page.textContent;
    expect(text, `${what}: ${complaints.join(" | ")}`).not.toContain("application error");
    expect(complaints.filter((c) => /hooks|#310|#300|failed to render|Cannot update/i.test(c)), what).toEqual([]);
    return text;
  };
  return { store, useStore, useAuthoring, step };
}
const project = { path: P, name: "pod", inputs: [{ role: "a", file: STEP, exists: true }], requirements: [], procedures: [] } as never;
/** The model of another file in the view. */
const shown = (file: string, sha256: string) => { const m = shape(); return { ...m, model: { ...m.model, files: [file], info: { ...m.model.info, files: [{ ...m.model.info.files[0], path: file, sha256 }] } } } as never as ReturnType<typeof shape>; };
const shape = () => ({ model: { key: "m", files: [STEP], info: model(["@1:plug", "@1:lid", "@1:boss"]), meshes: [] }, viewerStatus: "unavailable" as const, modelLoading: null });

it.each([[1440, 900], [1024, 700], [720, 450]])("one mounted window goes through a whole session (%i x %i)", async (w, h) => {
  const { store, useStore, useAuthoring, step } = await mount(w, h);
  expect(await step("nothing open", () => undefined)).toContain("Open STEP…");
  await step("a file is being read", () => useStore.setState({ modelLoading: "a.step" }));
  await step("a STEP file without a project", () => useStore.setState(shape()));
  await step("a project, still being read", () => useStore.setState({ project }));
  expect(await step("a project with checks", () => useAuthoring.setState({ doc: own() }))).toContain("Run");
  await step("the checks are running", () => useStore.setState({ jobs: [{ id: "j", kind: "project_check", state: "running", request: { kind: "project_check", project: P }, outputs: {}, elapsed_s: 1 }] as never }));
  const d = { ...doc(motion()), project: { name: "pod", file: P } } as never as ReturnType<typeof doc>;
  await step("a result", () => {
    useStore.setState({ jobs: [], docs: [d], activeDocPath: d.source.path, stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() } } });
    store.setRightTab("findings");
    store.selectFinding(d.findings[0].id, { frame: false });
  });
  expect(page.having("data-testid", "design-name").map((e) => e.textContent)).toEqual(["a.step"]);
  await step("the first violation", () => store.jumpFirstFailure());
  await step("the worst place", () => store.jumpWorst());
  await step("the plot is closed", () => store.setLayout({ dockCollapsed: true }));
  await step("the plot is there again", () => store.setLayout({ dockCollapsed: false }));
  await step("the server is gone", () => useStore.setState({ connection: "lost" }));
  await step("the server is back", () => useStore.setState({ connection: "ok" }));
  await step("all results", () => (store.clearFindingState(), store.setRightTab("findings")));
  await step("the project page", () => store.setRightTab("project"));
  // as an old file states it, with every word that the page must not repeat (audit of rc2, W1), and through the page's only door
  const raw = (o: object = {}, row: object = {}) => { const c = old(o, { id: "service/extract", parts: ["@1:lid", "@1:boss"], ...row }); return plainComparison({ ...c, before: { ...c.before, file: "/work/b.json", inputs: [{ file: "/work/old.step" }], ...(o as { before?: object }).before }, after: { ...c.after, file: null, inputs: [{ file: STEP }], ...(o as { after?: object }).after } }); };
  const cmp = raw();
  await step("a comparison", () => {
    const c = { ...d, comparison: cmp } as never as ReturnType<typeof doc>;
    useStore.setState({ docs: [c] });
    store.setDockTab("compare");
  });
  /** everything that can be read: the text, the tips and the labels */
  const readable = (e: MiniElement = page): string => [e.textContent, ...["data-tip", "title", "aria-label", "placeholder"].flatMap((k) => e.having(k).map((x) => x.getAttribute(k)))].join("\n");
  expect(readable()).toMatch(/Both were checked against the same requirements/);
  expect(readable()).toMatch(/Fail to pass, as recorded/);
  expect(readable()).not.toMatch(AFFIRMED);
  for (const [what, c, says] of [
    ["a comparison across two projects", raw({ same_project: false, after: { project: "cartridge" } }), /These results are of two different projects, bay and cartridge\. Nothing here counts as resolved/],
    ["a comparison across two requirements", raw({ same_requirements: false }, { definition_changed: true }), /The two results are about different requirements\. Nothing here counts as resolved/],
    ["a comparison that records neither", raw({ same_project: undefined, same_requirements: undefined }), /It is not recorded whether both results are of the same project\. Nothing here counts as resolved/],
  ] as const) {
    await step(what, () => useStore.setState({ docs: [{ ...d, comparison: c } as never] }));
    const panel = page.having("class", "mc-compare")[0];
    expect(panel.having("class", "mc-compare__say")[0].textContent, what).toMatch(new RegExp("^" + says.source)); // before anything else
    expect(readable(), what).not.toMatch(AFFIRMED);
    expect(readable(), what).not.toMatch(/Fail to pass|same requirements\. |[+−]\d\.\d{3} mm/);
    expect(panel.having("class", "mc-compare__pair").length, what).toBe(0); // no pair is held against another one
    expect(page.having("role", "region").map((e) => e.getAttribute("aria-label")), what).toContain("Comparison of two results");
    if (what.includes("projects")) expect(panel.having("class", "mc-compare__parts")[0].textContent, what).toBe("Changed partsParts of two different projects are not compared.");
  }
  // a trial of this minute with another file (second cold user, 3 to 5): the same mounted window, every place that speaks of it
  const path = "/work/pod/results/20261224T145440105Z-motioncheck.json";
  const t = { ...d, source: { ...d.source, path }, inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "b" }] };
  const said = await step("a trial", () => {
    useStore.setState({ docs: [{ ...t, comparison: { ...cmp, after: { ...cmp.after, file: null, inputs: [{ file: "/mail/b.step" }], verdict: "PASS" } } } as never], activeDocPath: path, ...shown("/mail/b.step", "b"), stale: { [path]: { stale: true, reasons: ["input a: this result checked b.step (a revision run): adopt the revision or re-run"], assessment: { status: "revision", reasons: [] } as never, checkedAt: Date.now() } } });
    store.setRightTab("findings");
  });
  expect(said).toMatch(/Trial with b\.step, calculated .*The project holds a\.step\. Guaranteed values come when you make it the project's file\./);
  expect(said).toContain("Make it the project's file and run");
  expect(said).not.toMatch(/adopt|re-run|STALE|earlier calculation|Repair verification/);
  expect(page.having("data-testid", "claim-chip")[0].textContent).toMatch(/trial/);
  await step("what comes next, for a trial", () => store.setRightTab("guide"));
  const same = await step("the project holds this very file (picture 34)", () => useStore.setState({ project: { ...(project as object), input_sha256: { a: "b" } } as never }));
  expect(same).toMatch(/has the same contents as the project's file\. Run the checks for guaranteed values/);
  expect(same).toContain("Run checks again");
  expect(same).not.toMatch(/The project holds a\.step|when you make it|when this is the project's file|Make it the project's file/);
  await step("and again another one", () => useStore.setState({ project }));
  expect(await step("the report of a trial is asked for", () => useStore.setState({ trialExport: true }))).toContain("Export the trial as it is");
  await step("the question is closed", () => useStore.setState({ trialExport: false }));
  await step("another model is in the view than the result's", () => useStore.setState({ ...shown("/mail/other.step", "o") }));
  expect(page.having("data-testid", "claim-chip").length).toBe(0); // no verdict beside a model that it was not made for
  expect(page.having("data-testid", "foreign-model").length).toBe(1);
  expect(page.having("data-testid", "tree-verdict").length).toBe(0); // nor in the list of checks
  // "Before": the earlier file with its own result; the comparison stays that of the later one (critic's third look, 1)
  const later = useStore.getState().docs[0];
  const past = await step("the earlier side of the comparison", () => {
    useStore.setState({ ...shape(), docs: [later, d], activeDocPath: d.source.path, comparedIn: path, revisionView: "before", dockTab: "compare", stale: {} });
    store.selectFinding(d.findings[0].id, { frame: false });
    store.setDockTab("compare");
  });
  expect(page.having("data-testid", "design-name").map((e) => e.textContent)).toEqual(["a.step"]);
  expect(past).toMatch(/Before: old\.step/);
  if (w >= 900) expect(page.having("data-testid", "tree-verdict").map((e) => e.textContent).join()).not.toBe(""); // below that the tree and the inspector share one side
  const over = await step("both sides at once", () => useStore.setState({ activeDocPath: path, comparedIn: null, revisionView: "overlay", ...shown("/mail/b.step", "b") }));
  if (w >= 900) expect(over).toContain("Verdicts of b.step");
  expect(page.having("data-testid", "hud").map((e) => e.textContent).join()).toMatch(/^$|b\.step/); // the mark in the view names the file, too
  await step("back at the project's own result, with the trial named", () => useStore.setState({ revisionView: "after", docs: [d], activeDocPath: d.source.path, ...shape(), laterTrial: { project: P, path, file: "b.step", verdict: "PASS" } }));
  expect(page.having("data-testid", "later-trial")[0].textContent).toMatch(/A later file was tried: b\.step, PASS as recorded\. Show it/);
  // the folder of a project was moved: its results are of the project at the former place, and say so (audit of rc2, W3)
  const elsewhere = { ...d, project: { name: "cartridge", file: "/former/cartridge.toml" } };
  const joined = await step("a result of another project beside the open one", () => (useStore.setState({ docs: [elsewhere], activeDocPath: d.source.path, laterTrial: null }), store.setRightTab("guide")));
  expect(joined).toMatch(/Checked was a\.step, with the requirements of project cartridge\. That is another project file than the open one, pod\./);
  expect(joined).not.toMatch(/requirements of project pod|a\.stepproject pod/);
  expect(page.having("class", "mc-docname").map((e) => e.getAttribute("aria-label")).join()).toMatch(/^a\.step, project cartridge, not the open one/);
  const former = await step("a result of this very project file at its former place", () => useStore.setState({ docs: [{ ...d, project: { name: "pod", file: "/former/pod.toml", sha256: "0" } }] as never }));
  expect(former).toMatch(/Checked was a\.step, with the requirements of project pod, when its project file was in another place\./);
  expect(former).not.toMatch(/not the open one|another project file/);
  await step("back at its own", () => useStore.setState({ docs: [d] }));
  expect(await step("another STEP file is opened beside the project", () => useStore.setState({ stepChoice: ["/mail/other.step"] }))).toMatch(/Open it by itself.*Check it as a revised STEP/);
  await step("the user stays", () => useStore.setState({ stepChoice: null, laterTrial: null }));
  await step("a project without checks", () => useAuthoring.setState({ doc: own([]) }));
  expect(await step("everything is closed", () => {
    useAuthoring.setState({ doc: null });
    useStore.setState({ project: null, docs: [], activeDocPath: null });
    store.closeModel();
    store.setRightTab("guide");
  })).toContain("Open STEP…");
});
/** Found on a picture of a walk (Dec 24, 19:53): "PASS unconfirmed" on a result that the server confirmed every 4 seconds. The bar took the time of its last tick for the present one, and a
 * confirmation that is later than "now" does not count (a clock that was set back). */
it("a confirmation counts in the moment in which it comes, not at the next tick of the bar's clock", async () => {
  const { useStore, step } = await mount(1440, 900), d = { ...doc(motion()), project: { name: "pod", file: P } } as never as ReturnType<typeof doc>;
  let now = 1_766_000_000_000;
  vi.spyOn(Date, "now").mockImplementation(() => now);
  const confirmed = (checkedAt: number) => useStore.setState({ stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt } } });
  const word = () => page.having("data-testid", "claim-chip")[0].textContent;
  await step("a current result", () => { useStore.setState({ ...shape(), project, docs: [d], activeDocPath: d.source.path }); confirmed(now); });
  expect(word()).toMatch(/current/);
  for (const ms of [300, 900, 1500]) { // no timer has fired in between
    now += ms;
    await step("the next confirmation", () => confirmed(now - 50));
    expect(word(), `after ${ms} ms`).toMatch(/current/);
    expect(word()).not.toMatch(/unconfirmed/);
  }
  now -= 3_600_000; // the clock is set back by an hour: that confirmation is not one of now
  await step("the clock is set back", () => useStore.setState({ toasts: [] , stale: { ...useStore.getState().stale } }));
  expect(word()).toMatch(/unconfirmed/);
});
/** Independent test set C, 18: "Inspector: application error (#185)" on the tolerance case of a movement. Its recorded place was a new object at every look, so the card drew itself without end. */
it("the tolerance case of a movement can be opened, and its recorded place is one and the same object", async () => {
  const { store, useStore, step } = await mount(1440, 900), base = doc(motion()), pair = ["@1:lid", "@1:boss"];
  const tol = { ...base.findings[0], id: "requirement:service/extract:tolerance", aspect: "tolerance", verdict: "FAIL", statements: [], margin: undefined, where: { xyz_mm: [1, 2, 3], pair, value: 10, scenario: { text: "tolerance case: t (y +0.450 mm)" }, json_path: "x" } };
  const d = { ...base, project: { name: "pod", file: P }, findings: [base.findings[0], tol] } as never as ReturnType<typeof doc>;
  await step("a result with tolerances", () => { useStore.setState({ ...shape(), project, docs: [d], activeDocPath: d.source.path, stale: {} }); store.setRightTab("findings"); store.selectFinding(d.findings[0].id, { frame: false }); });
  const text = await step("its tolerance case", () => store.selectFinding(tol.id, { frame: false }));
  expect(text).toContain("with tolerances");
  expect(complaints.filter((c) => /185|Maximum update depth|getSnapshot/i.test(c))).toEqual([]);
  const mark = () => store.viewedEvent(useStore.getState())?.mark;
  expect(mark()).toBeDefined();
  expect(mark()).toBe(mark());
});
/** A press on an element as React sees it (the small document of these tests has no events of its own). */
const pressed = (e: MiniElement) => {
  const key = Object.keys(e).find((k) => k.startsWith("__reactProps$")), p = key ? (e as unknown as Record<string, { onClick?: (e: object) => void }>)[key] : null;
  p?.onClick?.({ preventDefault: () => undefined, stopPropagation: () => undefined, currentTarget: e, target: e, clientX: 0, clientY: 0, detail: 1 });
  return !!p?.onClick;
};
const LEAVES = /^(Check a revised STEP|Edit this check|Run checks|Export|Save|Cancel|Open the earlier result|Report)/;
// three cases with room for a slow or busy computer: the test counts drawings, not seconds
it.each(["the own result", "a trial", "a comparison"])("a check with tolerances, %s: every entry and every button of the inspector, in every order of two, without a drawing that has no end", async (which) => {
  const { store, useStore, useAuthoring, step } = await mount(1440, 900), base = doc(motion()), op = base.findings[0], pair = ["@1:lid", "@1:boss"], AB = ["@1:plug", "@1:lid"];
  const S = (o: object) => ({ row: "r", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: pair, of: null, value: 0.9, unit: "mm", limit: 0.3, sense: "min", difference: 0.6, side: "spare", at: { param: "s", value: 10, unit: "mm" }, point_mm: [1, 2, 3], ...o });
  const bad = S({ status: "FAIL", value: 0.25, difference: 0.05, side: "missing", at: null, scenario: "tolerance case: t (y +0.450 mm)" }), scenario = { text: "tolerance case: t (y +0.450 mm)" };
  const moves = { ...op, verdict: "FAIL", verdicts: { nominal: "PASS", tolerance: "FAIL", overall: "FAIL" }, statements: [bad, S({ role: "other" })] };
  const its = { ...op, id: "requirement:service/extract:tolerance", aspect: "tolerance", verdict: "FAIL", requirement_id: op.requirement_id, statements: [bad], margin: undefined, changes: [{ item: "x", pair: null, text: "tighten t", amount_mm: null }], where: { xyz_mm: [1, 2, 3], pair, value: 10, scenario, json_path: "x" } };
  const rest = { ...op, id: "requirement:to1:nominal", requirement_id: "to1", procedure: undefined, operation: undefined, kind: "clearance", aspect: "nominal", verdict: "PASS", motion_id: undefined, margin: undefined, parts: AB, statements: [S({ between: AB, at: null })] };
  const far = { ...rest, id: "requirement:to1:tolerance", aspect: "tolerance", verdict: "FAIL", statements: [{ ...bad, between: AB }], where: { xyz_mm: [1, 2, 3], pair: AB, scenario, json_path: "x" } };
  const still = { ...base.motions[0], first_failure: undefined, limiting: { ...base.motions[0].limiting, distance_mm: 0.9, overlap: false }, worst: { ...base.motions[0].worst, distance_mm: 0.9, overlap: false } };
  const d = { ...base, project: { name: "pod", file: P }, verdict: { overall: "FAIL", nominal: "PASS", tolerance: "FAIL", procedures: "FAIL" }, findings: [moves, its, rest, far], motions: [still] } as never as ReturnType<typeof doc>;
  const most = async (what: string, run: () => void) => { const before = drawn, text = await step(what, run); expect(drawn - before, `${what}: drawings`).toBeLessThan(60); expect(complaints.filter((c) => /185|Maximum update depth|getSnapshot/i.test(c)), what).toEqual([]); return text; };
  const rows = () => page.having("role", "option").filter((e) => e.getAttribute("data-check") !== null), detail = () => page.having("class", "mc-detail")[0];
  const buttons = () => { const all: MiniElement[] = [], walk = (e: MiniElement) => { for (const c of e.children as MiniElement[]) { if (c.localName === "button" && c.getAttribute("aria-disabled") !== "true" && c.getAttribute("disabled") === null && !LEAVES.test(c.textContent.trim())) all.push(c); walk(c); } }; if (detail()) walk(detail()); return all; };
  const through = async (which: string) => {
    const names = rows().map((e) => e.getAttribute("data-check")!);
    for (const from of names) for (const to of names) {
      await most(`${which}: ${from}`, () => void pressed(rows().find((e) => e.getAttribute("data-check") === from)!));
      const count = buttons().length;
      for (let i = 0; i < (from === to ? count : 0); i++) {
        await most(`${which}: ${from}, button ${i}`, () => void (buttons()[i] && pressed(buttons()[i])));
        await most(`${which}: ${from} again`, () => void pressed(rows().find((e) => e.getAttribute("data-check") === from)!));
      }
      await most(`${which}: smallest gap at ${from}`, () => store.jumpWorst());
      await most(`${which}: ${from}, then ${to}`, () => void pressed(rows().find((e) => e.getAttribute("data-check") === to)!));
    }
    return names;
  };
  await most("a result with tolerances", () => { useStore.setState({ ...shape(), project, docs: [d], activeDocPath: d.source.path, stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() } } }); store.setRightTab("findings"); });
  if (which === "the own result") {
  const names = await through("own result");
  expect(names).toEqual(["extract", "as drawn: meets the limit", "with tolerances: does not meet the limit", "to1", "as drawn: meets the limit", "with tolerances: does not meet the limit"]);
  await most("the drawn half of the step", () => store.selectFinding(`${moves.id}#as-drawn`, { frame: false }));
  expect(page.having("data-testid", "half")[0].textContent).toBe("As drawn: meets the limit");
  const own = detail().textContent.split("Technical evidence")[0];
  expect(own).toContain("0.900 mm");
  expect(own).not.toMatch(/0\.250|tighten|\bFAIL\b|\bPASS\b/);
  expect(page.having("data-testid", "chart-hover")[0].textContent).toContain("lid / boss, as drawn");
  return;
  }
  // the same as a trial with another file, and beside a comparison, whose two sides are two results of the same checks
  if (which === "a trial") {
  const trial = { ...d, inputs: [{ slot: 1, role: "a", file: "/mail/b.step", sha256: "b" }] } as never as ReturnType<typeof doc>;
  await most("as a trial", () => useStore.setState({ docs: [trial], ...shown("/mail/b.step", "b") }));
  expect(await through("trial")).toHaveLength(6);
  return;
  }
  const sides = { ...d, comparison: plainComparison({ before: { file: "/work/pod/results/old.json", inputs: [{ file: "/work/old.step" }], verdict: "FAIL" }, after: { file: d.source.path, inputs: [{ file: STEP }], verdict: "FAIL" }, same_project: true, same_requirements: true, parts: [],
    rows: [{ id: "service/extract", kind: "move", presence: "both", parts: [], definition_changed: false, overall: { before: "FAIL", after: "FAIL" }, statements: { before: bad, after: bad } }] } as never) } as never as ReturnType<typeof doc>;
  const old = { ...d, source: { ...d.source, path: "/work/pod/results/old.json" } } as never as ReturnType<typeof doc>;
  await most("with a comparison", () => useStore.setState({ docs: [sides, old], activeDocPath: d.source.path, ...shape(), dockTab: "compare" }));
  expect(await through("compared, after")).toHaveLength(6);
  await most("the earlier side", () => useStore.setState({ activeDocPath: old.source.path, comparedIn: d.source.path, revisionView: "before" }));
  expect(await through("compared, before")).toHaveLength(6);
  void useAuthoring;
}, 120000);
