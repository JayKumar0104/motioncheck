import { describe, expect, it } from "vitest";
import type { EvidenceDoc, Finding, Interval, Motion, TreeNode } from "../contract";
import {
  changedSolids,
  resolvePartSolids,
  resolveSelectors,
  countByVerdict,
  currentPoses,
  docModelFiles,
  filterFindings,
  findingHighlights,
  findingLabel,
  flatFindingOrder,
  groupFindings,
  initialMotionValue,
  spelled,
  linspace,
  measurePair,
  pairCounterpart,
  modelMatchesDoc,
  sceneHidden,
} from "./logic";
import { adjacentMark, certifiedAt, coverage, timelineMarks, trackSegments } from "./tracks";
import { advance, clampValue, playStart, stepSize, stepValue } from "./playback";
import { oneRow } from "../test/motionFixture";

function finding(p: Partial<Finding> & { id: string }): Finding {
  return {
    requirement_id: p.id,
    kind: "swing",
    verdict: "PASS",
    aspect: "operation",
    headline: p.id,
    reasons: [],
    parts: [],
    faces: [],
    ...p,
  } as Finding;
}

function motion(p: Partial<Motion> = {}): Motion {
  return {
    id: "m1",
    finding_id: "f1",
    kind: "rotation",
    moving: ["@1:door"],
    rotation: { axis_point_mm: [125, -2, 0], axis_direction: [0, 0, 1], from_deg: 0, to_deg: 105 },
    param: { name: "theta", unit: "deg", min: 0, max: 105, convention: "right-hand about the hinge" },
    tracks: { certified: [], sampled: [] },
    witness_poses: [],
    ...p,
  } as Motion;
}

describe("findings", () => {
  const fs = [
    finding({ id: "svc", procedure: "svc", aspect: "procedure", verdict: "FAIL" }),
    finding({ id: "svc/swing", procedure: "svc", operation: "swing", verdict: "PASS" }),
    finding({ id: "svc/reach", procedure: "svc", operation: "reach", verdict: "FAIL", kind: "tool_approach" }),
    finding({ id: "gap", aspect: "nominal", verdict: "INCONCLUSIVE", kind: "clearance" }),
    finding({ id: "odd", aspect: "nominal", verdict: "ERROR" }),
  ];
  it("counts by verdict", () => {
    expect(countByVerdict(fs)).toEqual({ PASS: 1, FAIL: 2, INCONCLUSIVE: 1, ERROR: 1, NOT_RUN: 0 });
  });
  it("groups by procedure then requirements, keeping doc order", () => {
    const g = groupFindings(fs);
    expect(g.map((x) => x.key)).toEqual(["proc:svc", "__requirements"]);
    expect(g[0].head?.id).toBe("svc");
    expect(g[0].items.map((i) => i.finding.id)).toEqual(["svc/swing", "svc/reach"]);
    expect(g[0].items.every((i) => i.depth === 1)).toBe(true);
    expect(flatFindingOrder(g).map((f) => f.id)).toEqual(["svc", "svc/swing", "svc/reach", "gap", "odd"]);
  });
  it("filters by verdict and query", () => {
    expect(filterFindings(fs, { verdicts: ["FAIL"], query: "" }).map((f) => f.id)).toEqual(["svc", "svc/reach"]);
    expect(filterFindings(fs, { verdicts: [], query: "tool_approach" }).map((f) => f.id)).toEqual(["svc/reach"]);
    expect(filterFindings(fs, { verdicts: [], query: "svc reach" }).map((f) => f.id)).toEqual(["svc/reach"]);
  });
});

describe("labels", () => {
  it("shortens finding ids", () => {
    expect(findingLabel({ id: "operation:svc/swing", operation: "swing", aspect: "operation" })).toBe("swing");
    expect(findingLabel({ id: "procedure:svc", procedure: "svc", aspect: "procedure" })).toBe("svc");
    expect(findingLabel({ id: "requirement:gap:nominal", aspect: "nominal" })).toBe("gap");
    expect(findingLabel({ id: "rule:no_overlap", aspect: "nominal" })).toBe("no_overlap");
    expect(findingLabel({ id: "project:setup", aspect: "procedure" })).toBe("project setup");
    expect(findingLabel({ id: "plain", aspect: "nominal" })).toBe("plain");
  });
});

describe("scene", () => {
  it("hides removed and not-present solids", () => {
    const all = ["@1:a", "@1:b", "@1:c"];
    expect([...sceneHidden({ present: "*", removed: ["@1:b"], posed: [] }, all)]).toEqual(["@1:b"]);
    expect([...sceneHidden({ present: ["@1:a"], removed: [], posed: [] }, all)].sort()).toEqual(["@1:b", "@1:c"]);
    expect(sceneHidden(null, all).size).toBe(0);
  });
  it("poses state solids without a motion", () => {
    const mat = [1, 0, 0, 5, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    const p = currentPoses(null, null, { present: "*", removed: [], posed: [{ solids: ["@1:door"], mat4: mat }] });
    expect(p["@1:door"]).toEqual(mat);
  });
  it("starts the playhead at first failure, else worst, else min", () => {
    expect(initialMotionValue(motion({ first_failure: { value: 37.5 }, worst: { value: 50 } }))).toBe(37.5);
    expect(initialMotionValue(motion({ worst: { value: 50 } }))).toBe(50);
    expect(initialMotionValue(motion())).toBe(0);
    expect(initialMotionValue(motion({ first_failure: { value: 500 } }))).toBe(105);
  });
  it("highlights moving solids, parts and faces by verdict", () => {
    const f = finding({
      id: "x",
      verdict: "FAIL",
      parts: ["@1:door", "@1:frame"],
      faces: [{ solid: "@1:frame", face_index: 4, role: "obstacle" }],
    });
    const h = findingHighlights(f, motion(), null);
    expect(h).toContainEqual({ solid: "@1:door", role: "moving" });
    expect(h).toContainEqual({ solid: "@1:frame", role: "obstacle" });
    expect(h).toContainEqual({ solid: "@1:frame", face_index: 4, role: "fail" });
    const pass = findingHighlights({ ...f, verdict: "PASS" }, motion(), new Set(["@1:frame"]));
    expect(pass).toEqual([
      { solid: "@1:frame", role: "obstacle" },
      { solid: "@1:frame", face_index: 4, role: "limiting" },
    ]);
    // a counterpart with no face role is an obstacle on a FAIL, base on a PASS
    const g = finding({ id: "y", verdict: "FAIL", parts: ["@1:module", "@1:clip"], faces: [] });
    const mm = motion({ moving: ["@1:module"] });
    expect(findingHighlights(g, mm, null)).toContainEqual({ solid: "@1:clip", role: "obstacle" });
    expect(findingHighlights({ ...g, verdict: "PASS" }, mm, null)).toContainEqual({ solid: "@1:clip", role: "base" });
    expect(findingHighlights(g, mm, null)).toContainEqual({ solid: "@1:module", role: "moving" });
  });
  it("gives a gap at rest two colours: what is checked, and what it keeps clear of", () => {
    for (const verdict of ["FAIL", "PASS"] as const) {
      const f = oneRow(finding({ id: "r", verdict, parts: ["@1:connector", "@1:lid"], faces: [{ solid: "@1:connector", face_index: 2, role: "obstacle" }] }), { value_mm: 0.2, requirement_mm: 0.3, margin_mm: -0.1, pair: ["@1:connector", "@1:lid"] });
      const whole = findingHighlights(f, null, null).filter((h) => h.face_index === undefined);
      expect(whole).toEqual([{ solid: "@1:connector", role: "moving" }, { solid: "@1:lid", role: "obstacle" }]);
    }
  });
  it("finds the counterpart of the finding's pair", () => {
    const keys = new Set(["@1:door", "@1:enclosure", "@1:hinge_pin"]);
    const m = motion({ first_failure: { value: 17, pair: ["@1:door", "@1:enclosure"] } });
    expect(pairCounterpart(finding({ id: "x", parts: ["@1:door", "@1:hinge_pin"] }), m, keys)).toEqual(["@1:enclosure"]);
    expect(pairCounterpart(finding({ id: "x", parts: ["@1:door", "@1:hinge_pin"] }), motion(), keys)).toEqual(["@1:hinge_pin"]);
    expect(pairCounterpart(null, motion({ moving: ["@env:driver"], worst: { value: 0, pair: ["@env:driver", "@1:screw"] } }), new Set(["@1:screw"]))).toEqual(["@1:screw"]);
  });
  it("chooses the measure pair from the motion marks", () => {
    const keys = new Set(["@1:door", "@1:frame", "@1:screw"]);
    const m = motion({ worst: { value: 3, pair: ["@1:door", "@1:screw"] } });
    expect(measurePair(finding({ id: "x", parts: ["@1:door", "@1:frame"] }), m, keys)).toEqual(["@1:door", "@1:screw"]);
    expect(measurePair(finding({ id: "x", parts: ["@1:frame"] }), motion(), keys)).toEqual(["@1:door", "@1:frame"]);
    expect(measurePair(null, null, keys)).toBeNull();
  });
});

describe("docs", () => {
  const doc = {
    source: { path: "/r.json", sha256: "s", kind: "motioncheck.project_result" },
    tool: {},
    verdict: { overall: "PASS" },
    inputs: [
      { slot: 2, file: "/b.step", sha256: "bb" },
      { slot: 1, file: "/a.step", sha256: "aa" },
    ],
    findings: [],
    motions: [],
    unsupported: [],
    warnings: [],
  } as EvidenceDoc;
  it("orders model files by slot", () => {
    expect(docModelFiles(doc)).toEqual(["/a.step", "/b.step"]);
  });
  it("uses the after side of a comparison", () => {
    const c = {
      ...doc,
      comparison: {
        before: { inputs: [{ slot: 1, file: "/before.step" }] },
        after: { inputs: [{ slot: 1, file: "/after.step" }] },
        rows: [{ id: "r1", kind: "slide", presence: "both", parts: [] }],
        parts: [
          { alias: "tray", change: "moved", solids_before: ["@1:tray"], solids_after: ["@1:tray"] },
          { alias: "rail", change: "unchanged", solids_before: ["@1:rail"], solids_after: ["@1:rail"] },
        ],
      },
    } as EvidenceDoc;
    expect(docModelFiles(c)).toEqual(["/after.step"]);
    expect(changedSolids(c.comparison!, "before")).toEqual(["@1:tray"]);
    const noLists = {
      ...c.comparison!,
      parts: [{ alias: "cable_clip", change: "changed", solids_before: [], solids_after: [] }],
    };
    const solids = [
      { key: "@1:cable_clip", label: "cable_clip", path: "cable_clip" },
      { key: "@1:module", label: "module", path: "module" },
    ];
    expect(changedSolids(noLists, "after", { solids })).toEqual(["@1:cable_clip"]);
    expect(resolvePartSolids(noLists.parts[0], "after", { solids }).by).toBe("name");
    // selectors resolve through the tree, exactly; the name fallback is not used when selectors are stated
    const root = {
      id: "f",
      label: "f.step",
      path: "",
      slot: 1,
      kind: "file",
      selector: null,
      children: [
        { id: "c", label: "clip_renamed", path: "clip_renamed", slot: 1, kind: "part", selector: "clip_renamed", children: [], solids: ["@1:clip_renamed"] },
      ],
      solids: ["@1:clip_renamed"],
    } as unknown as TreeNode;
    const withSel = { ...noLists.parts[0], selectors_after: ["@1:clip_renamed"] };
    expect(resolvePartSolids(withSel, "after", { root, solids, files: [{ slot: 1 }] })).toEqual({
      keys: ["@1:clip_renamed"],
      by: "selector",
    });
    expect(resolveSelectors(["nothing"], { root, solids })).toEqual([]);
  });
  it("spells a part as the file does, and never gives it another name", () => {
    expect([spelled("coil_l3", ["coil_L3"]), spelled("usb_c_socket", ["USB-C socket"]), spelled("clip", ["cable_clip"]), spelled("coil_l3", ["coil_L3", "coil_l3"]), spelled("coil_l3", [])]).toEqual(["coil_L3", "USB-C socket", "clip", "coil_l3", "coil_l3"]);
  });
  it("matches a model by sha256", () => {
    const model = {
      files: [
        { slot: 1, path: "/a.step", sha256: "aa", units: [], solids: 1 },
        { slot: 2, path: "/b.step", sha256: "bb", units: [], solids: 1 },
      ],
    } as unknown as Parameters<typeof modelMatchesDoc>[0];
    expect(modelMatchesDoc(model, doc)).toBe(true);
    const other = { ...model!, files: [{ ...model!.files[0], sha256: "zz" }, model!.files[1]] };
    expect(modelMatchesDoc(other, doc)).toBe(false);
    expect(modelMatchesDoc(null, doc)).toBeNull();
  });
  it("spaces probe values", () => {
    const v = linspace(0, 105, 121);
    expect(v.length).toBe(121);
    expect(v[0]).toBe(0);
    expect(v[120]).toBe(105);
  });
});

describe("tracks", () => {
  const ivs: Interval[] = [
    { lo: 0, hi: 40, kind: "proved_clear" },
    { lo: 40, hi: 60, kind: "unproved" },
    { lo: 50, hi: 55, kind: "violation" },
    { lo: 200, hi: 300, kind: "proved_clear" },
    { lo: 30, hi: 30, kind: "contact_window" },
  ];
  it("clips, drops outside intervals and orders by paint order", () => {
    const s = trackSegments(ivs, 0, 100);
    expect(s.map((x) => x.kind)).toEqual(["proved_clear", "contact_window", "unproved", "violation"]);
    expect(s[0].x0).toBe(0);
    expect(s[0].x1).toBeCloseTo(0.4, 12);
    expect(s[1].point).toBe(true);
    expect(trackSegments(ivs, 5, 5)).toEqual([]);
  });
  it("classifies a value, most severe first", () => {
    expect(certifiedAt(ivs, 52).map((x) => x.kind)).toEqual(["violation", "unproved"]);
    expect(certifiedAt(ivs, 70)).toEqual([]);
    expect(certifiedAt(ivs, 40).map((x) => x.kind)).toEqual(["unproved", "proved_clear"]);
  });
  it("measures coverage as a union per kind", () => {
    const c = coverage(
      [
        { lo: 0, hi: 30, kind: "proved_clear" },
        { lo: 20, hi: 50, kind: "proved_clear" },
      ],
      0,
      100,
    );
    expect(c.proved_clear).toBeCloseTo(0.5, 12);
  });
  it("sorts markers and steps between them", () => {
    const m = motion({
      first_failure: { value: 37.5, bracket: [37, 38] },
      worst: { value: 52 },
      witness_poses: [{ witness_id: "w1", value: 105, mat4: [] }],
    });
    const marks = timelineMarks(m);
    expect(marks.map((x) => x.kind)).toEqual(["first_failure", "worst", "witness"]);
    expect(adjacentMark(marks, 37.5, 1)?.kind).toBe("worst");
    expect(adjacentMark(marks, 37.5, -1)).toBeNull();
    expect(adjacentMark(marks, 200, -1)?.kind).toBe("witness");
  });
});

describe("playback", () => {
  const deg = { min: 0, max: 105 };
  it("steps on a nice grid", () => {
    expect(stepSize(deg)).toBe(2);
    expect(stepValue(0, 1, deg)).toBe(2);
    expect(stepValue(3.3, 1, deg)).toBe(4);
    expect(stepValue(3.3, -1, deg)).toBe(2);
    expect(stepValue(4, -1, deg)).toBe(2);
    expect(stepValue(104, 1, deg)).toBe(105);
    expect(stepValue(105, 1, deg)).toBe(105);
    expect(stepValue(0, 1, deg, 10)).toBe(20);
  });
  it("wraps when looping", () => {
    expect(stepValue(105, 1, deg, 1, true)).toBe(0);
    expect(stepValue(0, -1, deg, 1, true)).toBe(105);
  });
  it("steps negative mm strokes", () => {
    const mm = { min: -60, max: -0.5 };
    expect(stepSize(mm)).toBe(1);
    expect(stepValue(-60, 1, mm)).toBe(-59);
    expect(stepValue(-1, 1, mm)).toBe(-0.5);
  });
  it("advances a full stroke in 4 s at 1x and stops at the end", () => {
    let v = 0;
    let ended = false;
    for (let i = 0; i < 40 && !ended; i++) ({ value: v, ended } = advance(v, 0.1, 1, deg, false));
    expect(ended).toBe(true);
    expect(v).toBe(105);
    expect(advance(0, 0.2, 2, deg, false).value).toBeCloseTo(10.5, 9);
  });
  it("wraps when looping and caps long frames", () => {
    const r = advance(100, 0.1, 4, deg, true);
    expect(r.ended).toBe(false);
    expect(r.value).toBeGreaterThanOrEqual(0);
    expect(r.value).toBeLessThan(105);
    expect(advance(0, 10, 1, deg, false).value).toBeCloseTo(105 / 16, 9);
  });
  it("restarts from the start when played at the end", () => {
    expect(playStart(105, deg)).toBe(0);
    expect(playStart(50, deg)).toBe(50);
    expect(clampValue(Number.NaN, deg)).toBe(0);
  });
});

import { certifiedRows, intervalStage, isConditional } from "./tracks";

describe("certified rows (P11-E2)", () => {
  const ivs = [
    { lo: 0, hi: 5, kind: "proved_clear", scope: "operation" },
    { lo: 0, hi: 2, kind: "proved_clear", scope: "stage", stage: "near_seat", pairs: [["@1:lid", "@1:base"]] },
    { lo: 2, hi: 5, kind: "proved_clear", scope: "stage clear_segment" },
    { lo: 3, hi: 4, kind: "violation", scope: "stage", stage: "near_seat" },
    { lo: 1, hi: 1, kind: "unproved" },
    { lo: 0, hi: 1, kind: "proved_clear", scope: "something_else" },
  ] as Interval[];
  it("keeps stage-scoped proved_clear off the operation row", () => {
    const rows = certifiedRows(ivs);
    expect(rows.map((r) => r.stage)).toEqual([null, "near_seat", "clear_segment", "(scope not stated)"]);
    expect(rows[0].intervals.map((i) => `${i.kind}:${i.lo}`)).toEqual(["proved_clear:0", "violation:3", "unproved:1"]);
    expect(rows[3].intervals.map((i) => i.scope)).toEqual(["something_else"]);
    expect(rows[1].intervals.map((i) => i.kind)).toEqual(["proved_clear", "violation"]);
    expect(rows[1].pairs).toEqual([["@1:lid", "@1:base"]]);
    expect(rows[2].intervals.map((i) => i.kind)).toEqual(["proved_clear"]);
  });
  it("reads stage names from either form", () => {
    expect(intervalStage({ lo: 0, hi: 1, kind: "proved_clear", scope: "stage near_seat" })).toBe("near_seat");
    expect(intervalStage({ lo: 0, hi: 1, kind: "proved_clear", scope: "operation" })).toBeNull();
  });
  it("detects conditional items", () => {
    expect(isConditional({ conditional: true })).toBe(true);
    expect(isConditional({ conditional: "yes" })).toBe(false);
    expect(isConditional(null)).toBe(false);
  });
});
