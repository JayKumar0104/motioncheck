/** Phase 19, browser review B8: the project was changed in a second window while a form is open. The form refuses to save and says "reload it"; this is the way to do
 * it from the form. What was typed is kept where saving it overwrites nothing of the other window, and is asked about where it would. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { useStore } from "../store";
import { setLeaveGuard } from "../store/store";
import { cancelEdit, decideHeld, heldBack, reloadForm, saveEdit, startEdit, startNew, updateSpec, useAuthoring } from "./store";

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
  it("asks whose values count when the other window changed the same check, and nothing is given up or sent before the answer", async () => {
    onDisk(doc("2", [check(0.5)]));
    await reloadForm();
    const { editor, doc: now } = useAuthoring.getState();
    expect([gap(), editor?.dirty]).toEqual([0.7, true]);
    expect(heldBack(editor, now)).toMatchObject({ gone: false, now: { spec: { values: { min_clearance_mm: 0.5 } } } });
    const apply = vi.mocked(api.authoringApply).mockClear();
    expect(await saveEdit()).toBe(false);
    expect(apply).not.toHaveBeenCalled();
    expect(said()).toMatch(/First say in the form whose values count/);
  });
  it("shows the other window's version when that one counts", async () => {
    onDisk(doc("2", [check(0.5)]));
    await reloadForm();
    decideHeld("theirs");
    expect(gap()).toBe(0.5);
    expect(useAuthoring.getState().editor?.dirty).toBe(false);
  });
  it("goes on with the typed one when that counts, on the version that the file has now", async () => {
    onDisk(doc("2", [check(0.5)]));
    await reloadForm();
    decideHeld("mine");
    expect(useAuthoring.getState().editor).toMatchObject({ dirty: true, replace: "requirement:room", on: { sha256: "2" } });
    expect(gap()).toBe(0.7);
    const apply = vi.mocked(api.authoringApply).mockClear();
    await saveEdit();
    expect(apply.mock.calls.map(([x]) => (x as { base_sha256?: string }).base_sha256)).toEqual(["2"]);
  });
  it("a check that is no longer in the file: the form says so, and closes or becomes a new check", async () => {
    onDisk(doc("2", []));
    await reloadForm();
    expect(heldBack(useAuthoring.getState().editor, useAuthoring.getState().doc)).toEqual({ gone: true, now: null });
    decideHeld("mine");
    expect(useAuthoring.getState().editor).toMatchObject({ replace: null, dirty: true, spec: { id: "room" } });
    expect(gap()).toBe(0.7);
    cancelEdit();
    useAuthoring.setState({ doc: doc("1", [check(0.2)]) });
    startEdit(check(0.2) as never);
    updateSpec((s) => void (s.values.min_clearance_mm = 0.7));
    await reloadForm();
    decideHeld("theirs");
    expect(useAuthoring.getState().editor).toBeNull();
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
