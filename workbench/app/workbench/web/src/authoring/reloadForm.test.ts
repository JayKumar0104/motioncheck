/** Phase 19, browser review B8: the project was changed in a second window while a form is open. The form refuses to save and says "reload it"; this is the way to do
 * it from the form. What was typed is kept where saving it overwrites nothing of the other window, and is asked about where it would. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { useStore } from "../store";
import { setLeaveGuard } from "../store/store";
import { cancelEdit, reloadForm, startEdit, startNew, updateSpec, useAuthoring } from "./store";

const spec = (gap: number) => ({ form: "clearance", id: "room", parts: {}, faces: {}, values: { min_clearance_mm: gap }, basis: null });
const check = (gap: number) => ({ ref: "requirement:room", container: "requirement", id: "room", editable: true, spec: spec(gap) });
const doc = (sha: string, checks: unknown[]) => ({ path: "/work/p.toml", sha256: sha, checks, procedures: [], states: [], parts: [], groups: [], inputs: [] }) as never;
const gap = () => useAuthoring.getState().editor?.spec.values.min_clearance_mm;
const said = () => useStore.getState().toasts.map((t) => t.message).join(" | ");
const onDisk = (d: never) => vi.spyOn(api, "authoringDoc").mockResolvedValue(d);
beforeEach(() => {
  useStore.setState({ toasts: [] });
  vi.spyOn(api, "authoringApply").mockRejectedValue(new Error("offline"));
  vi.spyOn(api, "project").mockRejectedValue(new Error("offline"));
  useAuthoring.setState({ doc: doc("1", [check(0.2)]), editor: null });
  startEdit(check(0.2) as never);
  updateSpec((s) => void (s.values.min_clearance_mm = 0.7));
});
afterEach(() => {
  setLeaveGuard(() => true);
  cancelEdit();
  useAuthoring.setState({ doc: null });
  vi.restoreAllMocks();
});

describe("a form whose project was changed elsewhere", () => {
  it("keeps what was typed when this check is the same in the file, and can be saved on the new file", async () => {
    onDisk(doc("2", [check(0.2), { ...check(1), ref: "requirement:other", id: "other" }]));
    const asked = vi.fn(() => true);
    setLeaveGuard(asked);
    await reloadForm();
    expect(useAuthoring.getState().doc?.sha256).toBe("2");
    expect(gap()).toBe(0.7);
    expect(useAuthoring.getState().editor).toMatchObject({ dirty: true, replace: "requirement:room", error: null });
    expect(asked).not.toHaveBeenCalled(); // nothing is lost, so nothing is asked
  });
  it("asks before it shows the other window's version of the same check, and then shows that", async () => {
    onDisk(doc("2", [check(0.5)]));
    const asked = vi.fn(() => true);
    setLeaveGuard(asked);
    await reloadForm();
    expect(asked).toHaveBeenCalledTimes(1);
    expect(gap()).toBe(0.5);
    expect(useAuthoring.getState().editor?.dirty).toBe(false);
  });
  it("changes nothing at all when the answer is no", async () => {
    onDisk(doc("2", [check(0.5)]));
    setLeaveGuard(() => false);
    await reloadForm();
    expect(useAuthoring.getState().doc?.sha256).toBe("1");
    expect(gap()).toBe(0.7);
  });
  it("closes the form of a check that is no longer in the file, and says so", async () => {
    onDisk(doc("2", []));
    await reloadForm();
    expect(useAuthoring.getState().editor).toBeNull();
    expect(said()).toMatch(/room is no longer in the project/);
  });
  it("keeps a new check, and gives it a free name when the other window took its name", async () => {
    cancelEdit();
    useAuthoring.setState({ doc: doc("1", []) });
    startNew("clearance", { id: "room" });
    updateSpec((s) => void (s.values.min_clearance_mm = 0.9));
    onDisk(doc("2", [check(0.5)]));
    await reloadForm();
    expect(useAuthoring.getState().doc?.sha256).toBe("2");
    expect(gap()).toBe(0.9);
    expect(useAuthoring.getState().editor).toMatchObject({ dirty: true, replace: null });
    expect(useAuthoring.getState().editor?.spec.id).not.toBe("room");
  });
  it("stays as it is when the file cannot be read, and says so", async () => {
    vi.spyOn(api, "authoringDoc").mockRejectedValue(new Error("gone"));
    await reloadForm();
    expect(gap()).toBe(0.7);
    expect(said()).toMatch(/Could not reload the project/);
  });
});
