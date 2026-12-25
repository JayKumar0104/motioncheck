/** Phase 19: the gap that is measured without being asked for. It must never be another place's, never push away what the user measured, and never
 * be drawn on geometry that is not the result's. (Phase 17's tests of late answers hold for the user's own measurements, unchanged.) */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Measurement } from "../contract";
import { api } from "../api";
import { doc, LID_PROFILE, model, motion } from "../test/motionFixture";
import * as store from "./store";

const { useStore } = store;
const blank = useStore.getState();
const KEYS = ["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:rail", "@1:housing"];
const dim = (mm: number) => ({ a: { solid: "a" }, b: { solid: "b" }, distance_mm: mm, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 1], exact: true, posed: true }) as unknown as Measurement;
const settle = async () => {
  for (let i = 0; i < 12; i++) await Promise.resolve();
};
let answers: ((m: Measurement | Error) => void)[] = [];
let asked: string[] = [];
beforeEach(() => {
  answers = [];
  asked = [];
  vi.spyOn(api, "stale").mockRejectedValue(new Error("offline"));
  vi.spyOn(api, "measure").mockImplementation(((_: string, a: { solid: string }, b: { solid: string }) => {
    asked.push(`${a.solid}|${b.solid}`);
    return new Promise((ok, fail) => answers.push((m) => (m instanceof Error ? fail(m) : ok(m))));
  }) as unknown as typeof api.measure);
  const d = doc(motion({ limiting: { pair: ["@1:lid", "@1:rail"], profile: LID_PROFILE, at: 10, mm: 0 } }));
  useStore.setState({
    docs: [d], activeDocPath: d.source.path, model: { key: "m", files: ["/work/a.step"], info: model(KEYS), meshes: [] },
    stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() } },
  });
  store.selectFinding(d.findings[0].id, { frame: false });
});
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});
const shown = () => useStore.getState().measurement?.distance_mm ?? null;

it("is the gap of the pair in view, and of no other", async () => {
  void store.measureShownGap(); // a failed movement opens at its worst place
  answers[0](dim(0));
  await settle();
  expect([asked, shown()]).toEqual([["@1:lid|@1:rail"], 0]);
  store.jumpFirstFailure();
  expect(shown()).toBeNull(); // the old place's number goes with the place
  void store.measureShownGap();
  answers[1](dim(0.295));
  await settle();
  expect([asked[1], shown()]).toEqual(["@1:plug|@1:boss", 0.295]);
});
it("an answer that comes after the parts have moved is dropped", async () => {
  void store.measureShownGap();
  store.setMotionValue(7);
  answers[0](dim(0.295));
  await settle();
  expect([shown(), useStore.getState().poseMeasure]).toEqual([null, null]);
});
describe("stands back", () => {
  it("before a measurement of the user, finished or on its way", async () => {
    useStore.setState({ measurement: dim(3) });
    expect(await store.measureShownGap()).toBe(false);
    useStore.setState({ measurement: null, measuring: true });
    expect(await store.measureShownGap()).toBe(false);
    expect([asked, useStore.getState().measurement]).toEqual([[], null]);
  });
  it("on other geometry than the result's, while a check is edited, and while the parts move", async () => {
    const s = useStore.getState();
    const other = model(KEYS, {}, "model-2");
    other.files[0].sha256 = "9".repeat(64);
    useStore.setState({ model: { ...s.model!, info: other } });
    expect(await store.measureShownGap()).toBe(false);
    useStore.setState({ model: s.model, playing: true });
    expect(await store.measureShownGap()).toBe(false);
    useStore.setState({ playing: false, preview: { poses: {}, motion: null, highlights: [] } });
    expect(await store.measureShownGap()).toBe(false);
    expect(asked).toEqual([]);
  });
});
it("a failure is quiet: no notification, no number, and it says so to its caller", async () => {
  const r = store.measureShownGap();
  answers[0](new Error("cannot measure"));
  expect(await r).toBe(false);
  expect([useStore.getState().toasts, useStore.getState().poseMeasure, shown()]).toEqual([[], null, null]);
});
