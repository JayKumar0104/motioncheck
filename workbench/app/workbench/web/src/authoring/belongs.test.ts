/** Browser review of rc4, N0: the form of project One stayed open when Two was opened, and its 0.3 mm was saved over Two's 0.9 mm, because both checks have the same
 * name. For every way in which the open project is replaced, with a form that was only looked at and with one in which something was typed: nothing of the first project
 * is shown in or written into the second, and nothing brings it back. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { closeProject, openExampleCopy, openPaths, openProject, setLeaveGuard, useStore } from "../store/store";
import { afterChange, belongsTo } from "./belongs";
import { useDfma } from "./dfma";
import {
  adoptInput, answerSecond, cancelEdit, createProject, openAuthoring, putGroup, redoEdit, reloadAuthoring, saveAndRun, saveEdit, startEdit, undoEdit, updateSpec, useAuthoring,
} from "./store";
import type { AuthoringDoc } from "./types";

const ONE = "/work/one.toml", TWO = "/work/two.toml";
const check = (gap: number, basis: string) => ({
  ref: "requirement:clearance", container: "requirement", id: "clearance", form: "clearance", editable: true,
  spec: { form: "clearance", id: "clearance", parts: {}, faces: {}, values: { min_clearance_mm: gap }, basis },
});
const file = (path: string, sha256: string, ...checks: object[]) => ({ path, sha256, checks, procedures: [], states: [], parts: [], groups: [], inputs: [] }) as unknown as AuthoringDoc;
let disk: Record<string, AuthoringDoc>;
let sent: { path: string; commit?: boolean; base_sha256?: string | null; action: { op: string; spec?: { values: Record<string, unknown> } } }[];
const S = () => useAuthoring.getState();
const said = () => useStore.getState().toasts.map((t) => t.message).join(" | ");
const settle = async () => {
  for (let i = 0; i < 40; i++) await Promise.resolve();
};
const later = async () => (await settle(), vi.advanceTimersByTime(500), await settle());
const written = () => sent.filter((x) => x.commit);
let asked = vi.fn<(what: string) => boolean>();
/** the shell's question (Workbench.tsx): only with something typed; yes gives it up */
const guard = (yes: boolean) => {
  asked = vi.fn<(what: string) => boolean>(() => yes);
  setLeaveGuard((what) => {
    if (!S().editor?.dirty) return true;
    if (!asked(what)) return false;
    cancelEdit();
    return true;
  });
};

beforeEach(async () => {
  vi.useFakeTimers();
  disk = { [ONE]: file(ONE, "a1", check(0.3, "reason of One")), [TWO]: file(TWO, "b1", check(0.9, "reason of Two")) };
  sent = [];
  vi.spyOn(api, "project").mockImplementation(async (path) => ({ path, name: path, inputs: [], requirements: [] }) as never);
  vi.spyOn(api, "authoringDoc").mockImplementation(async (path) => disk[path]);
  vi.spyOn(api, "authoringNew").mockImplementation(async () => disk[TWO]);
  vi.spyOn(api, "exampleCopy").mockResolvedValue({ folder: "/work", files: { project: TWO, step: [] } } as never);
  vi.spyOn(api, "authoringApply").mockImplementation((async (x: (typeof sent)[number]) => {
    sent.push(JSON.parse(JSON.stringify(x)));
    if (x.base_sha256 !== disk[x.path].sha256) throw Object.assign(new Error("the project file changed on disk"), { code: "conflict" });
    if (x.commit && x.action.op !== "put") disk[x.path] = { ...disk[x.path], sha256: disk[x.path].sha256 + "+" };
    return { ok: true, removed: [], problems: [], roles: {}, notes: [], anchors: [], diff: "", document: x.commit ? disk[x.path] : undefined };
  }) as never);
  useStore.setState({ project: null, toasts: [], docs: [], activeDocPath: null });
  guard(true);
  await openProject(ONE);
  await settle();
  startEdit(S().doc!.checks[0]);
  await later();
  sent = [];
});
afterEach(() => {
  setLeaveGuard(() => true);
  cancelEdit();
  useAuthoring.setState({ doc: null });
  useStore.setState({ project: null });
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const WAYS: Record<string, () => unknown> = {
  "File > Open, or a recent project": () => openProject(TWO),
  "a file given to the page": () => openPaths([TWO]),
  "a new project": () => createProject("/work", "two", []),
  "a sample": () => openExampleCopy({ id: "x", title: "X", kind: "motioncheck", files: { step: [] } } as never),
  "opened by the project editor": () => openAuthoring(TWO),
  "closed, and another one opened": async () => (closeProject(), await openProject(TWO)),
};
describe.each(Object.entries(WAYS))("another project: %s", (_, go) => {
  for (const typed of [false, true])
    it(typed ? "with something typed: asked once, and given up only on yes" : "with a form that was only looked at: it closes without a question", async () => {
      if (typed) updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
      await go();
      await later();
      expect(asked).toHaveBeenCalledTimes(typed ? 1 : 0);
      expect(S().doc?.path).toBe(TWO);
      expect(S().editor).toBeNull();
      // nothing brings the form back, and nothing of it reaches the file
      expect([undoEdit(), redoEdit(), await saveEdit()]).toEqual([false, false, false]);
      await saveAndRun();
      await later();
      expect(written()).toEqual([]);
      expect(sent.filter((x) => x.path === TWO)).toEqual([]);
      startEdit(S().doc!.checks[0]);
      await later();
      expect(S().editor?.spec).toMatchObject({ values: { min_clearance_mm: 0.9 }, basis: "reason of Two" });
      expect([undoEdit(), S().editor?.dirty]).toEqual([false, false]);
    });
});
it.each(Object.entries(WAYS).filter(([k]) => !k.startsWith("closed")))("the answer no leaves everything as it was, typing included: %s", async (_, go) => {
  guard(false);
  updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
  await go();
  await later();
  expect(asked).toHaveBeenCalledTimes(1);
  expect([S().doc?.path, S().editor?.spec.values.min_clearance_mm, S().editor?.on.path]).toEqual([ONE, 0.35, ONE]);
});

it("a form and another project put side by side in the store are taken apart, and saving writes nothing", async () => {
  useAuthoring.setState({ doc: disk[TWO], editor: { ...S().editor!, dirty: true } });
  expect(S().editor).toBeNull();
  expect(await saveEdit()).toBe(false);
  expect(await putGroup("tray", [], null, null, ONE)).toBe(false); // a group that was filled in for One
  expect(written()).toEqual([]);
  expect(said()).toMatch(/Not changed: this belongs to one\.toml, and two\.toml is open/);
});
it("the checks of the former project don't stand beside the name of one that can't be read", async () => {
  vi.spyOn(api, "authoringDoc").mockRejectedValue(new Error("not readable"));
  await openProject(TWO);
  await later();
  expect(useStore.getState().project?.path).toBe(TWO);
  expect([S().doc, S().editor]).toEqual([null, null]);
});
it("the drafts beside the form go with their project: a fastener that is being filled in, a group form that is asked for, the parts' names", async () => {
  useDfma.setState({ wizard: { id: "joint_of_one" } as never, screwForm: { id: "m2" }, doc: { sha256: "one" } as never });
  useAuthoring.setState({ groupForm: "tray", focused: "requirement:clearance", labels: { "@1:a": "lid of One" } });
  await openProject(TWO);
  await later();
  expect(useDfma.getState()).toMatchObject({ wizard: null, screwForm: null, doc: null });
  expect(S()).toMatchObject({ groupForm: false, groupTyped: false, focused: null, labels: {} });
});
it("what is typed while the other project is being read is kept for its own project", async () => {
  const kept = new Map<string, string>();
  vi.stubGlobal("sessionStorage", { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v), removeItem: (k: string) => void kept.delete(k) });
  try {
    const opening = openProject(TWO);
    updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
    await opening;
    await later();
    expect([S().doc?.path, S().editor]).toEqual([TWO, null]);
    expect(said()).toMatch(/unsaved edit of clearance belongs to one\.toml/);
    await openProject(ONE);
    await later();
    expect(S().editor).toMatchObject({ dirty: true, on: { path: ONE }, spec: { values: { min_clearance_mm: 0.35 } } });
    expect(written()).toEqual([]);
  } finally {
    cancelEdit();
    vi.unstubAllGlobals();
  }
});

describe("what comes back late", () => {
  it("a save that ends when another project is open changes nothing there and runs nothing", async () => {
    let done!: (x: unknown) => void;
    updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
    vi.spyOn(api, "authoringApply").mockImplementation((() => new Promise((ok) => (done = ok))) as never);
    const start = vi.spyOn(api, "runJob");
    const saving = saveAndRun();
    await openProject(TWO);
    await settle();
    startEdit(S().doc!.checks[0]);
    done({ ok: true, removed: [], problems: [], roles: {}, notes: [], anchors: [], diff: "", document: file(ONE, "a2", check(0.35, "reason of One")) });
    await saving;
    await settle();
    expect([useStore.getState().project?.path, S().doc?.path, S().editor?.on.path, S().editor?.spec.values.min_clearance_mm]).toEqual([TWO, TWO, TWO, 0.9]);
    expect(start).not.toHaveBeenCalled();
  });
  it("a save that fails then makes no form out of nothing", async () => {
    let fail!: (x: unknown) => void;
    updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
    vi.spyOn(api, "authoringApply").mockImplementation((() => new Promise((_, no) => (fail = no))) as never);
    const saving = saveEdit();
    await openProject(TWO);
    await settle();
    fail(new Error("offline"));
    expect(await saving).toBe(false);
    expect(S().editor).toBeNull();
  });
  it.each<[string, () => Promise<boolean>]>([
    ["a group", () => putGroup("tray", [], null)],
    ["a file made the project's own", () => adoptInput("a", "/work/b.step")],
  ])("%s, written when another project is open by then", async (_, act) => {
    let done!: (x: unknown) => void;
    vi.spyOn(api, "authoringApply").mockImplementation((() => new Promise((ok) => (done = ok))) as never);
    const doing = act();
    await openProject(TWO);
    await settle();
    done({ ok: true, removed: [], document: file(ONE, "a9", check(0.3, "reason of One")) });
    expect(await doing).toBe(false);
    expect([useStore.getState().project?.path, S().doc?.path, S().doc?.sha256]).toEqual([TWO, TWO, "b1"]);
  });
});

describe("another version of the same project", () => {
  const other = async (d: AuthoringDoc) => ((disk[ONE] = d), await reloadAuthoring(), await later());
  it("this check is as it was: the form goes on, typed or not, and saves over the new version only", async () => {
    for (const typed of [false, true]) {
      if (typed) updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
      await other(file(ONE, typed ? "a3" : "a2", check(0.3, "reason of One"), { ...check(5, ""), ref: "requirement:x", id: "x" }));
      expect(S().editor).toMatchObject({ dirty: typed, on: { sha256: typed ? "a3" : "a2" }, spec: { values: { min_clearance_mm: typed ? 0.35 : 0.3 } } });
    }
    expect(asked).not.toHaveBeenCalled();
    expect(await saveEdit()).toBe(true);
    expect(written()).toMatchObject([{ path: ONE, base_sha256: "a3", action: { spec: { values: { min_clearance_mm: 0.35 } } } }]);
  });
  it("this check has other values, nothing was typed: the form shows them", async () => {
    await other(file(ONE, "a2", check(0.8, "of the other window")));
    expect(S().editor).toMatchObject({ dirty: false, spec: { values: { min_clearance_mm: 0.8 }, basis: "of the other window" } });
    expect(undoEdit()).toBe(false);
  });
  it("this check has other values and so has the user: the typing stays, and it can't be saved over them unseen", async () => {
    updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
    await other(file(ONE, "a2", check(0.8, "of the other window")));
    expect(S().editor).toMatchObject({ dirty: true, on: { sha256: "a1" }, spec: { values: { min_clearance_mm: 0.35 } } });
    expect(S().editor?.error?.message).toMatch(/changed on disk/);
    expect(await saveEdit()).toBe(false);
    expect(written().map((x) => x.base_sha256)).toEqual(["a1"]); // the server refuses it: the file is "a2"
  });
  it("this check is gone and nothing was typed: the form closes", async () => {
    await other(file(ONE, "a2"));
    expect(S().editor).toBeNull();
  });
  it("a group or a file of the project itself, changed beside the open form, leaves the form", async () => {
    updateSpec((s) => void (s.values.min_clearance_mm = 0.35));
    expect(await putGroup("tray", [], null)).toBe(true);
    expect(await adoptInput("a", "/work/b.step")).toBe(true);
    await later();
    expect(S().editor).toMatchObject({ dirty: true, error: null, on: { sha256: "a1++" }, spec: { values: { min_clearance_mm: 0.35 } } });
    expect(await answerSecond("together")).toBe(false); // nothing was asked
  });
});

it("the rule itself", () => {
  const one = file(ONE, "1", check(0.3, "r")), ed = (dirty: boolean, replace: string | null = "requirement:clearance") => ({ on: belongsTo(one, replace, 7), replace, dirty });
  const table: [ReturnType<typeof ed>, AuthoringDoc | null, string][] = [
    [ed(false), null, "close"], [ed(true), null, "close"], [ed(false), file(TWO, "1", check(0.3, "r")), "close"], [ed(true), file(TWO, "1", check(0.3, "r")), "close"],
    [ed(true, null), file(TWO, "1"), "close"], [ed(true), one, "same"], [ed(true, null), file(ONE, "2"), "rebind"],
    [ed(false), file(ONE, "2", check(0.3, "r")), "rebind"], [ed(true), file(ONE, "2", check(0.3, "r")), "rebind"],
    [ed(false), file(ONE, "2", check(0.4, "r")), "reopen"], [ed(true), file(ONE, "2", check(0.4, "r")), "hold"],
    [ed(false), file(ONE, "2"), "close"], [ed(true), file(ONE, "2"), "hold"],
  ];
  table.forEach(([e, d, what], i) => expect([i, afterChange(e, d)]).toEqual([i, what]));
});
