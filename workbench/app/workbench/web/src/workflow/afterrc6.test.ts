/** The known issues of 0.19.0-preview that were on the page (KNOWN_ISSUES.md; browser reviews of rc5 and rc6), one test for each. */
// @ts-expect-error the page has no Node types; this test runs in Node
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { Finding, Motion, Statement } from "../contract";
import { eventInView, homeEvent, initialMotionValue, motionEvents, pairCounterpart, withCasePlaces } from "../store/logic";
import { plainComparison } from "./compared";
import { coverageCompared, coverageOf, coverageText } from "./coverage";
import { explain } from "./journey";
import { deciding, sideText } from "./statement";
import { headline, places, sentence, smallWord } from "./story";

const name = (k: string) => k.replace(/^@1:/, "");
const S = (o: Partial<Statement>): Statement => ({ row: "r", role: "other", status: "PASS", quantity: "gap", says: "gap", between: null, of: null, value: null, unit: "mm", at_most: false, overlap: false, overlap_mm: null,
  limit: 0.5, sense: "min", difference: null, side: null, at: null, point_mm: null, points_mm: null, scenario: null, ...o });
const F = (o: object) => ({ id: "operation:checks/out", requirement_id: "checks/out", kind: "translation", aspect: "operation", verdict: "FAIL", headline: "", parts: [], faces: [], reasons: [], ...o }) as unknown as Finding;

/** t_move.toml of the browser review: a carriage passes two posts. As drawn it keeps 0.7 to the left one (at 20.16) and 0.6 to the right one (at 40.08); the left post can stand 0.3 closer: 0.4 of 0.5. */
const L = ["@1:carriage", "@1:post_left"], R = ["@1:carriage", "@1:post_right"], THERE = 20.15625, DRAWN = 40.078125;
const mark = { value: DRAWN, pair: R, distance_mm: 0.6, overlap: false };
const way = { id: "motion:checks/out", finding_id: "operation:checks/out", kind: "translation", moving: ["@1:carriage"], param: { name: "s", unit: "mm", min: 0, max: 60, convention: "" }, witness_poses: [],
  tracks: { sampled: [], certified: [] }, worst: mark, limiting: mark } as unknown as Motion;
const tolCase = S({ row: "tolerance.worst_evaluated", role: "deciding", status: "FAIL", between: L, value: 0.4, difference: 0.1, side: "missing", scenario: "tolerance case: post (y -0.300 mm)" });
const where = { xyz_mm: [40.1562, 10.7, 1], pair: L, value: THERE, scenario: { text: "tolerance case: post (y -0.300 mm)", values: {} }, json_path: "x" };
const step = F({ verdicts: { nominal: "PASS", tolerance: "FAIL", overall: "FAIL" }, where, statements: [tolCase, S({ between: R, value: 0.6, difference: 0.1, side: "spare", at: { param: "s", value: DRAWN, unit: "mm" } })] });
const half = F({ id: "requirement:checks/out:tolerance", aspect: "tolerance", where, statements: [tolCase] });

describe("a move that fails only with its tolerances", () => {
  it.each([["the step", step], ["its tolerance half", half]])("%s opens at the pair that decides, and the plot stands there", (_, f) => {
    const v = initialMotionValue(way, f), view = eventInView(f, way, v, homeEvent(f, way)?.kind);
    expect(v).toBe(THERE);
    expect(view).toMatchObject({ kind: "scenario", exact: true, pair: L });
    expect(view!.pair).toEqual(deciding(f)!.between);
    expect(pairCounterpart(f, way, null, v, view!.kind)).toEqual(["@1:post_left"]);
  });
  it.each([["the step", step], ["its tolerance half", half]])("%s: the smallest gap as drawn names its own place, and the case has one of its own", (_, f) => {
    const p = places(f, way);
    expect(smallWord(way, f)).toBe("Smallest gap as drawn");
    expect([p.smallest?.mark.value, p.smallest?.pair]).toEqual([DRAWN, R]);
    expect([p.scenario?.mark.value, p.scenario?.pair, p.first]).toEqual([THERE, L, null]);
  });
  it("a server that gives the step no position on the way: that of its own tolerance half is taken, and no other's", () => {
    const text = "tolerance case: post (y -0.300 mm)", bare = () => F({ ...step, where: { ...where, value: undefined, scenario: text } });
    const [f] = withCasePlaces({ findings: [bare(), half] }).findings;
    expect(eventInView(f, way, initialMotionValue(way, f), homeEvent(f, way)?.kind)).toMatchObject({ kind: "scenario", pair: L, mark: { value: THERE } });
    for (const other of [{ requirement_id: "checks/in" }, { where: { ...where, pair: R } }, { where: { ...where, scenario: { text: "another case", values: {} } } }]) expect(withCasePlaces({ findings: [bare(), F({ ...half, ...other })] }).findings[0].where!.value).toBeUndefined();
  });
  it("a result without the place of the case, or one that fails as drawn already, is told as before", () => {
    const old = F({ ...step, where: { ...where, value: undefined, scenario: "tolerance case" } }), drawn = F({ ...step, statements: [S({ role: "deciding", status: "FAIL", between: R, value: 0.4, at: { param: "s", value: DRAWN, unit: "mm" } })] });
    for (const f of [old, drawn]) expect(motionEvents(f, way).map((e) => e.kind)).toEqual(["limiting"]);
    expect(places(old, way).scenario).toBeNull();
    expect(headline(step, way, name)).toBeNull(); // no place of the drawn parts is told as the reason
  });
});

describe("a declared end stop", () => {
  const says = "the declared end stop: the part touches it at the end of the way, as declared", stop = { against: ["@1:base"], left_out: [], subject: ["@1:carriage"], stops: [{ solid: "@1:far_block", state: "touches", says }] };
  const row = S({ role: "deciding", between: ["@1:carriage", "@1:base"], value: 1, difference: 0.5, side: "spare", at: { param: "s", value: 0, unit: "mm" } });
  const pass = (coverage: unknown, statements = [row]) => sentence(F({ verdict: "PASS", coverage, statements }), way, name);
  it("is called the stop, in the server's words, and is no part that room was kept from", () => {
    expect(coverageText(stop, name)).toEqual({ against: "Against base.", left: null, stop: `far_block is ${says}.` });
    expect(coverageText({ ...stop, against: [] }, name).against).toBe("Against no other part.");
    expect(coverageOf({ ...stop, stops: [{ solid: "@1:x" }, null, 5] })!.stops).toEqual([{ solid: "@1:x", state: "unknown", says: "the declared end stop: whether the part touches it at the end of the way is not decided or not recorded" }]);
  });
  it("the room is kept up to the stop, not all the way", () => {
    expect(pass(stop)).toMatch(/^carriage keeps the room that is needed up to the end stop\. The smallest measured gap is 1\.000 mm/);
    expect(pass(stop, [S({ ...row, value: null, at_least_mm: 0.531 })])).toMatch(/needed up to the end stop: at least 0\.531 mm to base/);
    expect(pass(stop, [])).toBe("Every position of the way up to the end stop has the room that is needed.");
    for (const c of [stop, { ...stop, stops: [] }]) expect(/all the way/.test(pass(c))).toBe(!c.stops.length);
  });
  it("a comparison keeps it", () => {
    const c = plainComparison({ rows: [{ id: "a", coverage: { before: stop, after: { against: ["@1:base", "@1:far_block"], left_out: [] } } }], parts: [], before: {}, after: {} }).rows[0].coverage!;
    expect(coverageCompared(c.before, c.after, name)).toMatch(/did not look at the same parts\. Before: Against base\. far_block is the declared end stop/);
  });
});

it("a STEP file that is empty or cut off: what is wrong, and what to do", () => {
  for (const said of ["cannot load /h/zero.step: the file is empty: it has 0 bytes", "cannot load /h/zero.step: /h/zero.step is empty: it has 0 bytes",
    "cannot load /h/damaged.step: the file is not complete: its last line, END-ISO-10303-21, is missing, so it was cut off when it was saved, copied or downloaded"]) {
    const e = explain(said, "bad_request");
    expect(e.todo).toMatch(/again/);
    expect(e.todo).toMatch(/open that file/);
    expect(`${e.what} ${e.todo}`).not.toMatch(/bad_request|HTTP/);
  }
});

it("the comparison of a board names the hole", () => {
  const room = S({ role: "deciding", status: "FAIL", quantity: "screw_room", says: "room for the screw in its hole", of: "bh1", value: -0.25, limit: 0.1, difference: 0.35, side: "missing", point_mm: [-15, 0, 0] });
  expect(sideText(room, "FAIL")).toBe("Room for the screw in its hole, bh1 at (\u221215.00, 0.00, 0.00): \u22120.250 mm, at least 0.100 mm");
  expect(sideText(room, "INCONCLUSIVE")).toMatch(/^Room for the screw in its hole, bh1 .*measured, no answer$/);
  expect(sideText({ ...room, of: null }, "FAIL")).toBe("Room for the screw in its hole: \u22120.250 mm, at least 0.100 mm");
});

it("words in the list of checks are not cut off, and the text of a button does not fade through its ground", () => {
  const css = (f: string) => readFileSync(new URL(`../styles/${f}`, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  expect(css("inspector.css")).toMatch(/\.mc-node--check \.mc-node__text > \* \{[^}]*white-space: normal;[^}]*overflow-wrap: anywhere/);
  for (const f of ["inspector.css", "panels.css", "controls.css"]) expect(css(f)).not.toMatch(/\.mc-node--check[^{]*\{[^}]*line-clamp/);
  for (const rule of css("controls.css").matchAll(/([^{}]*\.mc-i?btn\b[^{}]*)\{([^}]*)\}/g)) expect(`${rule[1].trim()} ${rule[2]}`).not.toMatch(/transition/);
});
