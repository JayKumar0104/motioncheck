/** Phase 18: an unsaved requirement form is kept for this tab and opened again after a reload, until it is saved or cancelled. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { useStore } from "../store";
import { cancelEdit, startNew, updateSpec, useAuthoring } from "./store";

const KEY = "mc.draft.v1";
const doc = (over = {}) => ({ path: "/work/p.toml", sha256: "1", checks: [], procedures: [], states: [], parts: [], groups: [], inputs: [], ...over }) as never;
const settle = async () => {
  for (let i = 0; i < 10; i++) await Promise.resolve();
};
let kept: Map<string, string>;
beforeEach(() => {
  kept = new Map();
  vi.stubGlobal("sessionStorage", {
    getItem: (k: string) => kept.get(k) ?? null,
    setItem: (k: string, v: string) => void kept.set(k, v),
    removeItem: (k: string) => void kept.delete(k),
  });
  vi.spyOn(api, "authoringApply").mockRejectedValue(new Error("offline"));
  useAuthoring.setState({ doc: doc(), editor: null });
});
afterEach(() => {
  cancelEdit();
  useAuthoring.setState({ doc: null });
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
/** The page is gone and comes back: what the tab kept is there, the state is not. */
async function reload(next = doc()) {
  const saved = kept.get(KEY);
  useAuthoring.setState({ doc: null, editor: null });
  if (saved) kept.set(KEY, saved);
  useAuthoring.setState({ doc: next });
  await settle();
  return useAuthoring.getState().editor;
}

describe("an unsaved form", () => {
  it("comes back with its values, still unsaved, in the Editor", async () => {
    startNew("clearance");
    updateSpec((s) => void (s.values.min_clearance_mm = 0.7));
    const ed = await reload();
    expect(ed?.spec.values.min_clearance_mm).toBe(0.7);
    expect(ed?.dirty).toBe(true);
    expect(useStore.getState().rightTab).toBe("editor");
  });
  it("does not come back once it was cancelled", async () => {
    startNew("clearance");
    cancelEdit();
    expect(kept.has(KEY)).toBe(false);
    expect(await reload()).toBeNull();
  });
  it("is not opened in another project, and stays kept for its own", async () => {
    startNew("clearance");
    expect(await reload(doc({ path: "/work/other.toml" }))).toBeNull();
    expect(kept.has(KEY)).toBe(true);
  });
  it("says so when the project file was changed meanwhile", async () => {
    startNew("clearance");
    expect(await reload(doc({ sha256: "2" }))).not.toBeNull();
    expect(useStore.getState().toasts.some((t) => /project file was changed since then/.test(t.message))).toBe(true);
  });
});
