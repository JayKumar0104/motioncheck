/** What the page says of the end stop, of the whole way, of what a check looked at, of an amount and of the number of checks is what the record says of it: with the field, with null, and with the field missing
 * (an older server or file). Null and missing are "not recorded", never a claim. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { EvidenceDoc, Finding, Motion, Statement } from "../../contract";
import { useStore } from "../../store";
import { codeCategory } from "../../store/findingCategory";
import { checkOrder, checksOnly, isOptional, tally } from "../../store/logic";
import { doc, LID, model, motion } from "../../test/motionFixture";
import { motionFloors } from "../dock/chartData";
import { coverageCompared, coverageText, kept, stopsOf } from "../../workflow/coverage";
import { firstToOpen } from "../../workflow/journey";
import { marginMeasures } from "../../workflow/product";
import { cardOf, deciding, limitAt, tellOne } from "../../workflow/statement";
import { betweenText, helps, sentence, sourceOf } from "../../workflow/story";
import { FindingsPanel } from "./FindingsPanel";
import { NextStep } from "./NextStep";

vi.mock("../../store/store", async (original) => {
  const m = await original<typeof import("../../store/store")>();
  return { ...m, useStore: Object.assign((select?: (s: unknown) => unknown) => (select ? select(m.useStore.getState()) : m.useStore.getState()), m.useStore) };
});
const blank = useStore.getState();
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

const name = (k: string) => k.replace(/^@1:/, ""), A = ["@1:car", "@1:wall"], STOP = ["@1:car", "@1:block"];
const S = (o: object = {}): Statement => ({ row: "result.pairs[0].closest", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: A, of: null, value: 1, unit: "mm", overlap: false, overlap_mm: null, limit: 0.5,
  sense: "min", difference: 0.5, side: "spare", at: { param: "s", value: 5, unit: "mm" }, point_mm: null, scenario: null, ...o }) as unknown as Statement;
const F = (o: object = {}) => ({ id: "operation:p/out", requirement_id: "p/out", procedure: "p", operation: "out", kind: "move", aspect: "operation", verdict: "PASS", headline: "", parts: A, faces: [], reasons: [], statements: [S()], ...o }) as unknown as Finding;
const W = (pairs?: object[]) => ({ id: "m", moving: ["@1:car"], param: { name: "s", unit: "mm", min: 0, max: 20, convention: "" }, witness_poses: [], tracks: { sampled: [], certified: [] }, pairs }) as unknown as Motion;
const base = { against: ["@1:wall"], left_out: [], subject: ["@1:car"] };
const stop = (state?: unknown, says = "the declared end stop: SERVER WORDS") => ({ ...base, stops: [{ solid: "@1:block", ...(state === undefined ? {} : { state }), says }] });
const text = (node: React.ReactNode) => renderToStaticMarkup(<>{node}</>).replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/&gt;/g, ">").replace(/\s+/g, " ");

describe("a declared end stop (1, 2)", () => {
  it("is called touched, and the way up to it, only when that was measured", () => {
    expect(sentence(F({ coverage: stop("touches") }), W(), name)).toMatch(/needed up to the end stop\. The/);
    for (const s of ["touches", "not_reached", "early"]) expect(coverageText(stop(s), name).stop).toBe("block is the declared end stop: SERVER WORDS.");
    for (const s of ["not_reached", "early", "unknown", null, undefined, "a_new_word", "toString", 5]) expect(sentence(F({ coverage: stop(s) }), W(), name), String(s)).toMatch(/^car keeps the room that is needed\. The/);
    expect(sentence(F({ coverage: { ...base, stops: [...stop("touches").stops, ...stop("unknown").stops] } }), W(), name)).not.toMatch(/end stop|all the way/);
  });
  it("without a state the older words, which claim the touch, are not repeated", () => {
    for (const s of [undefined, null, "a_new_word"]) expect(coverageText(stop(s, "the declared end stop: the part touches it at the end of the way, as declared"), name).stop).toBe("block is the declared end stop: whether the part touches it at the end of the way is not decided or not recorded.");
    expect(coverageText(stop("early", ""), name).stop).toBe("block is the declared end stop: the part runs into it before the end of the way.");
    for (const v of [undefined, null, {}, { stops: null }, { stops: [null, 5, {}] }]) expect(stopsOf(v)).toEqual([]);
  });
  it("a different state is a difference between two results", () => {
    expect(coverageCompared(stop("touches"), stop("early"), name)).toMatch(/^The two results did not look at the same parts/);
    expect(coverageCompared(stop("touches"), stop("touches"), name)).toBeNull();
  });
  it("its two quantities ask for contact and for no gap", () => {
    const left = S({ status: "FAIL", quantity: "stop_gap", says: "gap that is left to the declared end stop at the end of the way", between: STOP, value: 0.2, limit: 0, sense: "max", difference: 0.2, side: "missing" });
    expect(cardOf(left)).toMatchObject({ actual: "0.200 mm", required: "contact at the end of the way", rest: "0.200 mm", restName: "Too much", short: true });
    expect(tellOne(left, name)).toBe("car does not reach its end stop block: 0.200 mm is left; contact is asked for at the end of the way");
    const early = { ...left, quantity: "stop_early" };
    expect(tellOne(early, name)).toBe("car runs into its end stop block 0.200 mm before the end of the way; contact is asked for at the end of the way");
    expect(tellOne({ ...early, value: null, difference: null }, name)).toBe("car runs into its end stop block before the end of the way; how far before is not recorded; contact is asked for at the end of the way");
    expect(sentence(F({ verdict: "FAIL", statements: [left] }), W(), name)).toMatch(/^car does not reach its end stop block/);
  });
  it("no gap is asked for to a part that has to be touched", () => {
    const rows = (contact: unknown) => ({ ...W([{ id: "a", pair: STOP, roles: [], evaluated: true, contact, requirement_mm: 0.5 }]), limiting: { value: 0, pair: STOP } }) as unknown as Motion;
    expect([limitAt(rows("end_of_travel"), STOP, 3), limitAt(rows(false), STOP, 3)]).toEqual([null, 0.5]);
    expect([motionFloors(rows("end_of_travel")), motionFloors(rows(false))]).toEqual([[], [{ lo: 0, hi: 20, mm: 0.5 }]]);
  });
});

describe("all the way (3)", () => {
  const where = "not between car and rail at the declared guide g, where they touch or come closer all the way";
  it("is said only of a record that shows that nothing was excepted", () => {
    for (const c of [base, { ...base, stops: [] }, { against: null, left_out: null, stops: [] }]) expect(sentence(F({ coverage: c }), W(), name)).toMatch(/needed all the way\. /);
    for (const c of [undefined, null, { against: ["@1:wall"], left_out: [] }, { against: null, left_out: null, subject: [] }]) expect(sentence(F({ coverage: c }), W(), name)).toMatch(/^car keeps the room that is needed\. /);
    for (const contact of ["usb_mating", "end_of_travel"]) expect(kept(F({ coverage: base }), W([{ pair: STOP, contact }]))).toBeNull();
  });
  it("a lift, a slide or a hinge has its exception named, or nothing is said", () => {
    for (const kind of ["lift_off", "slide", "swing"]) {
      expect(sentence(F({ kind, coverage: base, margin: { proved_mm: 0.1, proved_where: where } }), W(), name)).toContain(`car keeps the room that is needed, ${where}. The smallest`);
      for (const margin of [undefined, null, {}, { proved_mm: 0.1, proved_where: null }, { proved_where: 5 }]) expect(sentence(F({ kind, coverage: base, margin }), W(), name)).toMatch(/^car keeps the room that is needed\. /);
    }
  });
  it("an insertion or a plug with a declared contact has it too", () => {
    const apart = "apart from 1 pair with a declared contact";
    for (const kind of ["insertion", "usb_mating"]) expect(kept(F({ kind, aspect: "nominal", coverage: base, margin: { proved_mm: 0.1, proved_where: apart } }), W())).toEqual({ where: apart });
  });
  it("stands beside every proven number", () => {
    const s = S({ value: null, at_least_mm: 0.7, difference: null, side: null, at: null }), f = (o: object) => F({ coverage: base, statements: [s], ...o });
    expect(sourceOf(s, f({ kind: "slide", margin: { proved_mm: 0.2, proved_where: where } }), W())).toBe(`proven, ${where}; nothing had to be measured`);
    expect(sourceOf(s, f({ kind: "slide" }), W())).toBe("proven by the checker; nothing had to be measured");
    expect(sourceOf(s, f({}), W())).toBe("proven everywhere on the way; nothing had to be measured");
    expect(sourceOf(s, f({ coverage: stop("touches") }), W())).toBe("proven up to the end stop; nothing had to be measured");
    expect(sourceOf(s, f({ coverage: undefined }), W())).toBe("proven by the checker; nothing had to be measured");
    expect(sentence(f({ kind: "slide", margin: { proved_mm: 0.2, proved_where: where } }), W(), name)).toBe(`car keeps the room that is needed, ${where}. It is at least 0.700 mm to wall, proven there; nothing had to be measured; 0.500 mm is needed.`);
    expect(marginMeasures({ proved_mm: 0.2, proved_where: where }).map((m) => m.name)).toEqual([`certified margin (${where}) ≥`]);
    for (const m of [{ proved_mm: 0.2, proved_where: null }, { proved_mm: 0.2 }]) expect(marginMeasures(m).map((x) => x.name)).toEqual(["certified margin ≥"]);
    expect(betweenText(0.6, false, null, "from 2.00 to 9.00 mm")).toBe("Between the measured positions from 2.00 to 9.00 mm at least 0.600 mm is certain; elsewhere on the way the gap can be smaller.");
  });
});

describe("the row that decides with tolerances (4)", () => {
  it("can be of a pair that no tolerance touches, and says so", () => {
    const row = "tolerance.worst_evaluated.lower_margin_not_affected_by_tolerances";
    const f = F({ aspect: "tolerance", verdict: "FAIL", statements: [S({ row, status: "FAIL", value: 0.3, difference: 0.2, side: "missing" }), S({ role: "other", row: "tolerance.worst_evaluated", scenario: "tolerance case: x" })] });
    expect(sourceOf(deciding(f)!, f)).toBe("recorded by the checker as drawn; no stated tolerance touches these two parts, so it is the same in every case");
    expect(sentence(f, null, name)).toContain("0.300 mm");
    for (const scenario of [null, undefined, "tolerance case: x"]) expect(sourceOf(S({ scenario }))).not.toMatch(/no stated tolerance/);
  });
});

describe("what a check looked at (5)", () => {
  it("null is not recorded, and an empty list is none", () => {
    for (const c of [undefined, null, {}, { against: null, left_out: null }]) expect(coverageText(c, name).against).toBe("Which parts this check looked at is not recorded.");
    expect(coverageText({ against: null, left_out: null, stops: stop("touches").stops }, name)).toEqual({ against: "Which parts this check looked at is not recorded.", left: null, stop: "block is the declared end stop: SERVER WORDS." });
    for (const left_out of [null, undefined]) expect(coverageText({ against: ["@1:wall"], left_out }, name).against).toBe("Against wall. Which other parts were there is not recorded.");
    expect(coverageText({ against: ["@1:wall"], left_out: [] }, name).against).toBe("Against wall.");
    expect(coverageText({ against: [], left_out: [] }, name).against).toBe("Against no other part.");
  });
});

describe("what would help (6)", () => {
  const change = (o: object) => helps(F({ verdict: "FAIL", statements: [], changes: [{ item: A.join(" | "), pair: A, text: "Move it by 0.2 mm toward (0.958, 0.287, 0.000).", direction: "(0.958, 0.287, 0.000)", ...o }] }), null, name)[0];
  it("a word on how far an amount goes only where the record has it", () => {
    expect(change({ checker_mm: 0.2 }).amount).toBe("minimum");
    expect(change({ checker_mm: null }).amount).toBeNull();
    expect(change({}).amount).toBe("unknown");
    expect(change({ checker_mm: null, amount_mm: 0.31, contains: { overlap_mm: null, required_mm: 0.3, proof_mm: 0.01 } }).amount).toBe("pass");
    expect(change({ checker_mm: null, amount_mm: 0.5, contains: { overlap_mm: null, required_mm: 0.3, proof_mm: 0.01 } }).amount).toBeNull();
    expect(change({ checker_mm: null }).text).toContain("toward (0.958, 0.287, 0.000)");
  });
});

it("a hole that this check cannot measure is an unsupported condition, and a reason without words is no blank (7)", () => {
  for (const c of ["tilted_hole", "stepped_hole", "unsupported_hole_shape", "non_cylindrical_wall"]) expect(codeCategory(c)).toBe("unsupported_condition");
  expect(sentence(F({ verdict: "ERROR", reasons: [{ code: "", status: "", message: "" }] }), null, name)).toBe("The check did not finish: no reason was recorded.");
});

describe("how many checks passed (8)", () => {
  const op = (id: string, verdict: string, o: object = {}) => F({ id: `operation:p/${id}`, requirement_id: `p/${id}`, operation: id, verdict, ...o });
  const SETUP = { id: "project:setup", requirement_id: "project", kind: "project_setup", aspect: "nominal", procedure: undefined, operation: undefined, parts: [], statements: [] };
  const show = (findings: Finding[], overall: string | null) => {
    const d = { ...doc(motion({ first: null })), findings, motions: [], verdict: { overall } } as unknown as EvidenceDoc;
    useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: null, stale: {}, model: { key: "k", files: [], info: model([...LID]), meshes: [] } });
    return [text(<FindingsPanel />), text(<NextStep />)];
  };
  it("effective_required decides; without it what was declared; without both the step counts", () => {
    expect([{ effective_required: false }, { effective_required: false, required: true }, { effective_required: null, required: false }, { required: false }].map((x) => isOptional(x))).toEqual([true, true, true, true]);
    expect([{}, { effective_required: null }, { effective_required: true, required: false }, { required: null }].map((x) => isOptional(x))).toEqual([false, false, false, false]);
  });
  it("an optional step is no passed check, and its FAIL is not held against a PASS", () => {
    for (const w of show([op("a", "PASS"), op("b", "PASS"), op("c", "FAIL", { effective_required: false })], "PASS")) {
      expect(w).toMatch(/All 2 checks passed/);
      expect(w).toContain("1 more is not required and decides nothing; it did not pass.");
      expect(w).not.toMatch(/3 checks/);
    }
    for (const w of show([op("a", "PASS"), op("c", "PASS", { effective_required: false })], "PASS")) {
      expect(w).toMatch(/The check passed.*this one check/);
      expect(w).not.toMatch(/2 checks/);
    }
    for (const w of show([op("c", "PASS", { effective_required: false })], "PASS")) {
      expect(w).toContain("1 is not required and decides nothing.");
      expect(w).not.toMatch(/The check passed|All \d+ checks/);
    }
    for (const effective_required of [null, undefined, true]) for (const w of show([op("a", "PASS"), op("c", "PASS", { effective_required })], "PASS")) expect(w).toMatch(/All 2 checks passed/);
  });
  it("a result without any check claims none", () => {
    for (const verdict of ["PASS", "ERROR"]) {
      const f = F({ ...SETUP, verdict, reasons: [{ code: "setup_error", status: "ERROR", message: "no part is called lid" }] });
      expect(checksOnly([f])).toEqual([]);
      expect(sentence(f, null, name)).toBe("This result holds no check: no part is called lid. Nothing was checked.");
      const [list, next] = show([f], verdict);
      expect(next).toContain("This result holds no check");
      for (const w of [list, next]) expect(w).not.toMatch(/The check passed|All \d+ checks/);
    }
  });
  it("checks that passed beside a whole that did not are not called all passed", () => {
    const all = [op("a", "PASS"), op("b", "PASS")];
    expect(tally(all, "FAIL")).toMatchObject({ passed: false, head: "Each of the 2 checks passed by itself, but the result as a whole did not" });
    for (const overall of ["PASS", null, undefined]) expect(tally(all, overall)).toMatchObject({ passed: true, head: "All 2 checks passed", beside: null });
    expect(tally([], "PASS")).toMatchObject({ passed: false, head: null });
    expect(tally([op("a", "FAIL"), op("b", "PASS")], "FAIL").head).toBe("1 of 2 checks did not pass");
  });
  it("the optional ones come last, and none of them is opened by itself", () => {
    const all = [op("c", "FAIL", { effective_required: false }), op("a", "PASS"), op("b", "FAIL")];
    expect(checkOrder(all).map((f) => f.operation)).toEqual(["b", "a", "c"]);
    expect([firstToOpen(all)?.operation, firstToOpen(all.slice(0, 2)) ?? null]).toEqual(["b", null]);
  });
});
