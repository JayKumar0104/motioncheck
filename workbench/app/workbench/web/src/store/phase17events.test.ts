/** Phase 17 (contract P2, P3, P6): highlights, marker, probe target and measured pair follow the event on screen. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EvidenceDoc, Measurement } from "../contract";
import { api } from "../api";
import * as store from "./store";
import * as logic from "./logic";
import { doc, LID, LID_PROFILE, model, motion, PLUG, PLUG_PROFILE, TRAY, TRAY_PROFILE } from "../test/motionFixture";

const { useStore } = store;
const blank = useStore.getState();
const KEYS = ["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:rail", "@1:housing"];

function open(d: EvidenceDoc, keys = KEYS, labels: Record<string, string> = {}): void {
  useStore.setState({
    docs: [d],
    activeDocPath: d.source.path,
    stale: { [d.source.path]: { stale: false, reasons: [], assessment: { status: "current" } as never, checkedAt: Date.now() } },
    model: { key: "k", files: ["/work/a.step"], info: model(keys, labels), meshes: [] },
  });
  store.selectFinding(d.findings[0].id, { frame: false });
}
/** The solids drawn as the moving partner and its counterpart: full role colour, no dimmed override. */
const emphasised = () =>
  useStore.getState().highlights.filter((h) => h.face_index === undefined && !h.color && h.role !== "base").map((h) => h.solid).sort();
const faces = () => useStore.getState().highlights.filter((h) => h.face_index !== undefined).map((h) => `${h.solid}#${h.face_index}`).sort();
const marker = () => useStore.getState().markers[0];

beforeEach(() => {
  vi.spyOn(api, "stale").mockRejectedValue(new Error("offline"));
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

const FAR = ["@1:lid", "@1:rail"]; // the limiting pair against another obstacle than the first violation's
const apart = () => {
  const m = motion({ limiting: { pair: FAR, profile: LID_PROFILE, at: 10, mm: 0 } });
  m.first_failure!.faces = [{ solid: "@1:boss", face_index: 1, role: "obstacle" }];
  m.limiting!.faces = m.worst!.faces = [{ solid: "@1:rail", face_index: 2, role: "obstacle" }];
  return doc(m);
};

describe("two events of two pairs", () => {
  it("First failure shows the first violation: solids, face, location and name", () => {
    open(apart());
    store.jumpWorst();
    store.jumpFirstFailure();
    expect(useStore.getState().motionValue).toBe(1.78);
    expect(emphasised()).toEqual(["@1:boss", "@1:plug"]);
    expect(faces()).toEqual(["@1:boss#1"]);
    expect(marker().xyz_mm).toEqual([1.78, 0, 0]);
    expect(marker().label).toContain("plug / boss");
  });
  it("Worst shows the limiting pair: solids, face, location and name", () => {
    open(apart());
    store.jumpWorst();
    expect(useStore.getState().motionValue).toBe(10);
    expect(emphasised()).toEqual(["@1:lid", "@1:rail"]);
    expect(faces()).toEqual(["@1:rail#2"]);
    expect(marker().xyz_mm).toEqual([10, 0, 0]);
    expect(marker().label).toContain("lid / rail");
  });
  it("the measured pair is the event's", () => {
    const d = apart();
    const [f, m] = [d.findings[0], d.motions[0]];
    const keys = new Set(KEYS);
    expect(logic.measurePair(f, m, keys, 1.78)).toEqual(PLUG);
    expect(logic.measurePair(f, m, keys, 10)).toEqual(FAR);
  });
  it("no other pair is measured when the event's pair is not in the model", () => {
    const d = apart();
    const keys = new Set(KEYS.filter((k) => k !== "@1:rail"));
    expect(logic.measurePair(d.findings[0], d.motions[0], keys, 10)).toBeNull();
  });
  it("the probe's counterpart is the event's obstacle", () => {
    const d = apart();
    const counterpart = logic.pairCounterpart as (...a: unknown[]) => string[];
    expect(counterpart(d.findings[0], d.motions[0], new Set(KEYS), 1.78)).toEqual(["@1:boss"]);
    expect(counterpart(d.findings[0], d.motions[0], new Set(KEYS), 10)).toEqual(["@1:rail"]);
  });
  it("two events at one pose keep the one that was asked for", () => {
    const m = motion({ first: { pair: PLUG, profile: PLUG_PROFILE, at: 10 }, limiting: { pair: FAR, profile: LID_PROFILE, at: 10, mm: 0 } });
    open(doc(m));
    store.jumpFirstFailure();
    expect(emphasised()).toEqual(["@1:boss", "@1:plug"]);
    store.jumpWorst();
    expect(emphasised()).toEqual(["@1:lid", "@1:rail"]);
    expect(marker().label).toContain("lid / rail");
  });
  it("a datum face is neither failing nor limiting", () => {
    const d = apart();
    d.findings[0].faces.push({ solid: "@1:housing", face_index: 7, role: "base", label: "datum floor" });
    open(d);
    for (const jump of [store.jumpFirstFailure, store.jumpWorst]) {
      jump();
      expect(useStore.getState().highlights.find((h) => h.face_index === 7)?.role).toBe("base");
    }
  });
  it("the finding's own location is not drawn as an event's: it names its pair and pose", () => {
    const m = motion();
    delete m.first_failure!.near;
    open(doc(m));
    store.jumpFirstFailure();
    // the only recorded location is the limiting pair's suggested change, measured at s = 12.5
    expect(marker()?.kind).not.toBe("failure");
    expect(marker()?.label).toContain("lid / boss");
    expect(marker()?.label).toContain("12.5");
  });
});

describe("one event, or none", () => {
  it("first and limiting pair equal", () => {
    open(doc(motion({ first: { pair: LID, profile: LID_PROFILE, at: 9.7 }, others: [{ pair: PLUG, profile: PLUG_PROFILE }] })));
    store.jumpFirstFailure();
    expect(emphasised()).toEqual(["@1:boss", "@1:lid"]);
    store.jumpWorst();
    expect(emphasised()).toEqual(["@1:boss", "@1:lid"]);
    expect(marker().label).toContain("limiting case");
  });
  it("a PASS opens at its limiting pair", () => {
    open(doc(motion({ first: null })));
    expect(useStore.getState().motionValue).toBe(10);
    expect(useStore.getState().highlights.find((h) => h.solid === "@1:lid")).toEqual({ solid: "@1:lid", role: "moving" });
    expect(marker().label).toContain("lid / boss");
  });
});

describe("identity", () => {
  it("the order of the rows, the parts and the moving solids changes nothing", () => {
    open(apart());
    store.jumpWorst();
    const want = [emphasised(), faces(), marker()];
    const m = motion({ limiting: { pair: FAR, profile: LID_PROFILE, at: 10, mm: 0 }, limitingRowFirst: true });
    m.limiting!.faces = m.worst!.faces = [{ solid: "@1:rail", face_index: 2, role: "obstacle" }];
    m.moving.reverse();
    const d = doc(m);
    d.findings[0].parts.reverse();
    d.findings[0].faces.reverse();
    open(d);
    store.jumpWorst();
    expect([emphasised(), faces(), marker()]).toEqual(want);
  });
  it("two identical solids with one label stay two solids, by name too", () => {
    const [a, b] = ["@1:left/clip", "@1:right/clip"];
    const m = motion({ first: { pair: [a, "@1:boss"], profile: PLUG_PROFILE, at: 1.78 }, limiting: { pair: [b, "@1:boss"], profile: LID_PROFILE, at: 10, mm: 0 }, others: [{ pair: TRAY, profile: TRAY_PROFILE }] });
    open(doc(m), [a, b, "@1:tray", "@1:boss", "@1:housing"], { [a]: "clip", [b]: "clip" });
    store.jumpFirstFailure();
    expect(emphasised()).toEqual(["@1:boss", a]);
    const first = marker().label;
    store.jumpWorst();
    expect(emphasised()).toEqual(["@1:boss", b]);
    expect(first).toContain("left/clip / boss");
    expect(marker().label).toContain("right/clip / boss");
  });
});

describe("names while the result's geometry is not loaded", () => {
  it("come from the result, and tell the same part in two files apart", () => {
    const d = doc(motion({ first: { pair: ["@1:cart", "@1:clip"], profile: PLUG_PROFILE, at: 1.78 }, limiting: { pair: ["@1:cart", "@2:clip"], profile: LID_PROFILE, at: 10, mm: 0 }, others: [] }));
    const name = logic.solidNamer(logic.docSolids(d));
    expect(["@1:cart", "@1:clip", "@2:clip", "@3:other"].map(name)).toEqual(["cart", "1:clip", "2:clip", "3:other"]);
  });
});

describe("a comparison row", () => {
  it("its marker names the result and the pose it was recorded at", () => {
    const d = doc();
    const row = {
      id: "service/extract", kind: "move", presence: "both", resolution: "resolved_failure", parts: ["@1:lid", "@1:boss"], json_path: "requirements[0]",
      where: { xyz_mm: [1, 2, 3] as [number, number, number], side: "before" as const, at_stroke_mm: 2, json_path: "requirements[0].nominal.where" },
    };
    const cmp = { before: {}, after: {}, headline: "", counts: {}, rows: [row], parts: [], procedures: [], verified_fixes: [], unverified_resolutions: [] };
    open({ ...d, comparison: cmp });
    // Phase 19 (critic's third look, 1): the place of the earlier side is marked on the earlier model only, not on the later one with the words "before result"
    store.selectCompareRow("service/extract");
    expect(useStore.getState().markers).toEqual([]);
    useStore.setState({ revisionView: "before" });
    store.selectCompareRow("service/extract");
    expect(marker().label).toContain("before result");
    expect(marker().label).toContain("s = 2.000 mm");
  });
});

describe("a dimension belongs to its pose", () => {
  const dim = (a: string, b: string, distance_mm: number, posed = true) =>
    ({ a: { solid: a }, b: { solid: b }, distance_mm, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 1], exact: true, posed, method: "exact" }) as unknown as Measurement;
  it("a measured distance goes away when the pose changes", async () => {
    open(apart());
    store.jumpFirstFailure();
    vi.spyOn(api, "measure").mockResolvedValue(dim("@1:plug", "@1:boss", 0.295));
    await store.measureAtPose();
    expect(useStore.getState().measurement?.distance_mm).toBe(0.295);
    store.jumpWorst();
    expect(useStore.getState().measurement).toBeNull();
    expect(useStore.getState().poseMeasure).toBeNull();
  });
  it("a dimension between two solids that do not move stays", () => {
    open(apart());
    useStore.setState({ measurement: dim("@1:boss", "@1:housing", 3, false) });
    store.setMotionValue(4);
    expect(useStore.getState().measurement?.distance_mm).toBe(3);
  });
});
