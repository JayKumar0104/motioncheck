/** Phase 19: menus, keys and the tools of the view are one set of commands. */
import { afterEach, describe, expect, it, vi } from "vitest";
import { model } from "../../test/motionFixture";
import * as store from "../../store";
import { useFlow } from "../../workflow/modules";
import { COMMANDS, runCommand } from "./actions";
import { MENUS, type Entry } from "./MenuBar";

const { useStore } = store;
const blank = useStore.getState();
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});
const flat = (list: Entry[]): Entry[] => list.flatMap((e) => (e.kind === "sub" ? [e, ...flat(e.items)] : [e]));
const KEYS = ["@1:lid", "@1:boss", "@1:board"];
const open = () => useStore.setState({ model: { key: "m", files: ["/a.step"], info: model(KEYS), meshes: [] }, viewerStatus: "ready" });

describe("menus", () => {
  it("open in every state, with nothing open and with a model", () => {
    for (const set of [() => undefined, open]) {
      set();
      for (const m of MENUS) expect(flat(m.entries()).length, m.id).toBeGreaterThan(2);
    }
  });
  it("reach every command", () => {
    const reached = new Set(MENUS.flatMap((m) => flat(m.entries()).map((e) => e.id)));
    expect(COMMANDS.map((c) => c.id).filter((id) => !reached.has(id))).toEqual([]);
  });
  it("say why an entry cannot run, in words", () => {
    for (const e of MENUS.flatMap((m) => flat(m.entries())))
      if (e.kind === "item" && e.reason) expect(e.reason, e.id).toMatch(/^[A-Z].*[a-z]/);
  });
  it("no key belongs to two commands", () => {
    const keys = COMMANDS.flatMap((c) => (c.kbd ? [c.kbd] : []));
    expect(keys.filter((k, i) => keys.indexOf(k) !== i)).toEqual([]);
  });
  it("name no code of the checker and no file format of ours", () => {
    for (const c of COMMANDS) expect(c.label, c.id).not.toMatch(/toml|json|witness|verdict|_/i);
  });
});

describe("undo of the view", () => {
  const seen = () => [Object.keys(useStore.getState().hidden), useStore.getState().isolated];
  it("brings hidden parts back one step at a time, and again", () => {
    open();
    store.selectSolids(["@1:lid"]);
    expect(runCommand("hide")).toBe(true);
    store.selectSolids(["@1:boss"]);
    runCommand("isolate");
    expect(seen()).toEqual([["@1:lid"], ["@1:boss"]]);
    runCommand("undo");
    expect(seen()).toEqual([["@1:lid"], null]);
    runCommand("undo");
    expect(seen()).toEqual([[], null]);
    expect(runCommand("undo")).toBe(false); // nothing left: it says so instead of doing something else
    runCommand("redo");
    expect(seen()).toEqual([["@1:lid"], null]);
  });
  it("Show all can be taken back, too", () => {
    open();
    store.setHidden(["@1:lid", "@1:boss"], true);
    runCommand("show-all");
    expect(seen()[0]).toEqual([]);
    runCommand("undo");
    expect(seen()[0]).toEqual(["@1:lid", "@1:boss"]);
  });
  it("another model does not inherit it", () => {
    open();
    store.setHidden(["@1:lid"], true);
    store.closeModel();
    expect(runCommand("undo")).toBe(false);
  });
});
it("Escape leaves one thing at a time: the tool, the cut, face picking, the selection", () => {
  open();
  store.selectSolids(["@1:lid"]);
  store.setSelectMode("face");
  store.setSection({ enabled: true });
  useStore.setState({ measureMode: true });
  const at = () => { const s = useStore.getState(); return [s.measureMode, s.section.enabled, s.selectMode, s.selection.solids.length]; };
  const steps = [at()];
  for (let i = 0; i < 4; i++) { store.escape(); steps.push(at()); }
  expect(steps).toEqual([[true, true, "face", 1], [false, true, "face", 1], [false, false, "face", 1], [false, false, "part", 1], [false, false, "part", 0]]);
});

it("Find possible problems asks for the scan that it names, from the menu and from the button alike", () => {
  open();
  runCommand("tool-autoscan");
  expect(useFlow.getState()).toMatchObject({ module: "autoscan", step: 1, autostart: true });
  runCommand("tool-ecad");
  expect(useFlow.getState().module).toBe("ecad");
});
