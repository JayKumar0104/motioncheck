/** A finding opens on the row that decides its verdict (rc4; independent test set C, run on rc3). Beside FAIL stood "Actual 0.500, Required 0.300, To spare 0.200" of a lift-off that touches its seat beside the
 * declared faces (lo4), and "plug to panel 0.800, required 0.500, to spare 0.300" of a plug that runs into its socket (pl3). The rows are those of the server for these scenes, in the order
 * that made the page go wrong: the passing one is called deciding. A check that fails with its stated tolerances (to1, to3) is a FAIL, not a PASS with a line below it. */
import { describe, expect, it } from "vitest";
import type { Finding, Motion, Statement } from "../contract";
import { checksOnly, eventInView, findingOf, halvesOf, homeEvent, initialMotionValue, marginText, oneVerdict, statedFinding } from "../store/logic";
import { askedFor, cardOf, deciding, inView, spotOf, tellOne } from "./statement";
import { betweenText, headline, places, sentence, smallWord, sourceOf } from "./story";

const name = (k: string) => k.replace(/^@1:/, "");
const S = (o: Partial<Statement>): Statement => ({ row: "r", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: null, of: null, value: null, unit: "mm", at_most: false, overlap: null, overlap_mm: null,
  limit: null, sense: "min", difference: null, side: null, at: null, point_mm: null, points_mm: null, scenario: null, ...o });
const at = (value: number) => ({ param: "t", value, unit: "mm" as const });
const way = (id: string, min: number, max: number, o: object) => ({ id, finding_id: id, kind: "translation", moving: [], param: { name: "t", unit: "mm", min, max, convention: "" }, witness_poses: [], tracks: { sampled: [], certified: [] }, ...o }) as unknown as Motion;
const F = (o: object) => ({ id: "f", requirement_id: "f", kind: "lift_off", aspect: "operation", verdict: "FAIL", headline: "", parts: [], faces: [], reasons: [], ...o }) as unknown as Finding;

const LB = ["@1:lid", "@1:base"];
const lo4way = way("lo4", 0, 8, { tracks: { sampled: [], certified: [{ kind: "violation", lo: 0, hi: 0, pair: LB, requirement_mm: null }] },
  first_failure: { value: 0, pair: LB, kind: "undeclared_contact", near: { xyz_mm: [-2, 305, 10], value: 0 } }, worst: { value: 0.5, pair: LB, distance_mm: 0.5, overlap: false }, limiting: { value: 0.5, pair: LB, overlap: false } });
const lo4 = F({ statements: [S({ between: LB, value: 0.5, limit: 0.3, difference: 0.2, side: "spare", at: at(0.5), overlap: false, point_mm: [-20, 295, 10] }), S({ role: "first", status: "FAIL", between: LB, value: 0, at: at(0), point_mm: [-2, 305, 10] })] });

const PP = ["@1:plug", "@1:panel"], PR = ["@1:plug", "@1:recept"];
const pl3way = way("pl3", -20, 0.5, { pairs: [{ id: "a", pair: PP, roles: ["limiting"], evaluated: true, status: "PASS", requirement_mm: 0.5 }, { id: "b", pair: PR, roles: ["first_violation"], evaluated: true, status: "FAIL", requirement_mm: 0 }],
  tracks: { sampled: [], certified: [{ kind: "interference", lo: -6.498214, hi: 0.5, pair: PR, requirement_mm: 0 }] },
  first_failure: { value: -6.498214, pair: PR, kind: "interference" }, worst: { value: -4, pair: PP, distance_mm: 0.8, overlap: false }, limiting: { value: -4, pair: PP, overlap: false } });
const gapRow = S({ between: PP, value: 0.8, limit: 0.5, difference: 0.3, side: "spare", at: at(-4), overlap: false, point_mm: [5, 74.5, -3.8] });
const pl3 = F({ kind: "usb_mating", aspect: "nominal", statements: [gapRow, S({ role: "first", status: "FAIL", between: PR, value: null, limit: 0, overlap: true, at: at(-6.498214) })] });
/** the same scene as the server tells it from tonight on: the row of the depth, at the station where that was measured */
const deep = F({ kind: "usb_mating", aspect: "nominal", statements: [S({ status: "FAIL", between: PR, value: 0, limit: 0, overlap: true, overlap_mm: 0.1, difference: 0.1, side: "missing", at: at(0.2) }), { ...gapRow, role: "other" }] });

/** the server's real answer for it (Dec 24, 21:08): the depth decides and has no station, and the first violation of the same two parts stands beside it */
const real = F({ kind: "usb_mating", aspect: "nominal", statements: [S({ status: "FAIL", between: PR, value: 0, limit: 0, overlap: true, overlap_mm: 0.1, difference: 0.1, side: "missing", point_mm: [0, 75.45, 0] }), { ...gapRow, role: "other" },
  S({ role: "first", status: "FAIL", between: PR, value: null, limit: 0, overlap: true, at: at(-6.498214) })] });

const LH = ["@1:lid", "@1:hook"], LM = ["@1:lid", "@1:beam"];
const lo2way = way("lo2", 0, 8, { tracks: { sampled: [], certified: [{ kind: "violation", lo: 3.783203, hi: 8, pair: LH, requirement_mm: 0.3 }, { kind: "violation", lo: 6.705, hi: 8, pair: LM, requirement_mm: 0.3 }, { kind: "interference", lo: 7.002, hi: 8, pair: LM, requirement_mm: 0.3 }] },
  first_failure: { value: 3.783203, pair: LH, kind: "below_minimum" }, worst: { value: 7, pair: LM, distance_mm: 0, overlap: true }, limiting: { value: 7, pair: LM, overlap: true } });
const lo2 = F({ where: { xyz_mm: [-3, 115.2, 16], pair: LH, value: 3.783203, json_path: "x" }, statements: [S({ status: "FAIL", between: LM, value: 0, limit: 0.3, difference: 0.3, side: "missing", overlap: true, at: at(7), point_mm: [-25, 85, 19] }),
  S({ role: "first", status: "FAIL", between: LH, value: 0.294959, limit: 0.3, difference: 0.005041, side: "missing", overlap: false, at: at(3.783203), point_mm: [-3, 115.2, 16] })] });

describe("beside FAIL stands the row that fails", () => {
  it.each([["lo4", lo4, lo4way, 0], ["pl3", pl3, pl3way, -6.498214], ["pl3 by its depth", deep, pl3way, -6.498214], ["pl3 as the server gives it", real, { ...pl3way, limiting: { ...pl3way.limiting!, worst_observed_mm: 0.8 } } as Motion, -6.498214], ["lo2", lo2, lo2way, 7]] as const)("%s opens there, with its own card", (_n, f, m, value) => {
    const s = deciding(f)!;
    expect(s.status).toBe("FAIL");
    expect(initialMotionValue(m, f)).toBe(value);
    const view = eventInView(f, m, value, homeEvent(f, m)?.kind);
    expect([view!.exact, view!.pair, inView(f, view)?.status, !!inView(f, view)?.overlap]).toEqual([true, s.between, "FAIL", !!s.overlap]);
    expect(cardOf(s)).toMatchObject({ short: true });
    expect(cardOf(s)!.restName).not.toBe("To spare");
    expect(JSON.stringify([headline(f, m, name), sentence(f, m, name), marginText(f)])).not.toMatch(/0\.500 mm|0\.800 mm|spare|\+0/);
  });
  it("says what decides: a contact beside the seat, an overlap in the socket", () => {
    expect(headline(lo4, lo4way, name)).toBe("lid touches base outside the declared seat, at 0.00 mm");
    expect(cardOf(deciding(lo4))).toMatchObject({ actual: "touching, overlapping, or at most 0.0001 mm apart", required: null, rest: null });
    for (const f of [pl3, deep, real]) {
      expect(headline(f, pl3way, name)).toBe("plug runs into recept at 13.50 mm after the start");
      expect(cardOf(deciding(f))).toEqual({ what: null, actual: "overlap", required: "no overlap", rest: null, restName: null, short: true });
    }
    expect(headline(lo2, lo2way, name)).toBe("lid runs into beam at 7.00 mm. The first violation is lid to hook at 3.78 mm.");
  });
  it("the place that passes can be gone to, and is not called the smallest gap of the check", () => {
    expect([smallWord(lo4way, lo4), smallWord(pl3way, pl3), smallWord(pl3way, deep), smallWord(lo2way, lo2), smallWord({ ...lo2way, tracks: { sampled: [], certified: [] }, worst: { ...lo2way.worst!, overlap: null } } as Motion, lo2), smallWord(lo4way, null)]).toEqual(["Smallest gap elsewhere", "Smallest gap elsewhere", "Smallest gap elsewhere", "No gap left", "No gap left", "Smallest measured gap"]);
    for (const f of [pl3, deep]) expect(cardOf(inView(f, places(f, pl3way).smallest))).toMatchObject({ actual: "0.800 mm", restName: "To spare" }); // asked for, it is told
  });
  it("the place in the evidence is the deciding row's, not the first violation's", () => {
    expect(spotOf(lo2, lo2way)).toMatchObject({ xyz_mm: [-25, 85, 19], pair: LM, value: 7 });
    expect(spotOf({ ...lo2, where: { xyz_mm: [-25, 85, 19], mover_xyz_mm: [-25, 85, 18], pair: LM, value: 7, json_path: "y" } } as unknown as Finding, lo2way)).toMatchObject({ mover_xyz_mm: [-25, 85, 18] });
    expect(spotOf(pl3, pl3way)).toBeUndefined();
  });
  it("when no row has the verdict, no number stands beside it", () => {
    for (const verdict of ["FAIL"]) expect(deciding(F({ verdict, statements: [S({ between: LB, value: 0.5, limit: 0.3, difference: 0.2, side: "spare" })] }))).toBeNull();
    expect(deciding(F({ verdict: "PASS", statements: [S({ value: 0.5 })] }))).not.toBeNull();
    expect(deciding(F({ verdict: "PASS", statements: [S({ status: "FAIL", value: 0.5 })] }))).toBeNull();
  });
});

describe("what is known without a measurement, and between two of them", () => {
  it("a proven bound is one: rounded down, and called at least", () => {
    const s = S({ between: LB, limit: 0.3, at_least_mm: 0.4169 });
    expect(cardOf(s)).toEqual({ what: null, actual: "at least 0.416 mm", required: "0.300 mm", rest: "at least 0.116 mm", restName: "To spare", short: null });
    expect(cardOf({ ...s, at_least_mm: 0.415 })).toMatchObject({ rest: "at least 0.115 mm" }); // 0.415 - 0.3 is 0.11499999999999999 in a computer
    expect(cardOf({ ...s, at_least_mm: 0.3 })).toMatchObject({ rest: null });
    const sw2 = F({ kind: "swing", verdict: "PASS", statements: [s] });
    expect(sentence(sw2, way("sw2", 0, 90, { param: { name: "a", unit: "deg", min: 0, max: 90, convention: "" } }), name)).toBe("lid keeps the room that is needed all the way: at least 0.416 mm to base, proven everywhere on the way; nothing had to be measured; 0.300 mm is needed.");
    expect(sourceOf(s)).toBe("proven everywhere on the way; nothing had to be measured");
    expect(tellOne(s, name)).toBe("lid and base are at least 0.416 mm apart; 0.300 mm is needed");
    expect(cardOf({ ...s, at_least_mm: null })).toBeNull();
  });
  it("of a gap found at tried positions the difference is a measured, rounded number: no bound is made of it", () => {
    const s = S({ status: "FAIL", between: LB, value: 0.238, limit: 0.3, difference: 0.062, side: "missing", sampled: true });
    expect(cardOf(s)).toMatchObject({ actual: "0.238 mm", rest: "0.062 mm", restName: "Missing" }); // that it can be more between the positions stands below the card (betweenText)
    expect(betweenText(null, false, "0.062 mm")).toBe("Between the measured positions the gap can be smaller. So more than 0.062 mm can be missing."); // sw1: 0.084 is the truth
    expect(betweenText(null, false)).toBe("Between the measured positions the gap can be smaller.");
  });
});

describe("a check that fails with its tolerances", () => {
  const AB = ["@1:a", "@1:b"], drawn = S({ between: AB, value: 0.7, limit: 0.5, difference: 0.2, side: "spare", overlap: false }), bad = S({ status: "FAIL", between: AB, value: 0.45, limit: 0.5, difference: 0.05, side: "missing", overlap: false, scenario: "tolerance case: t_a (x +0.250 mm)" });
  const nominal = F({ id: "requirement:to1:nominal", requirement_id: "to1", kind: "clearance", aspect: "nominal", verdict: "PASS", statements: [drawn] }), tolerance = F({ id: "requirement:to1:tolerance", requirement_id: "to1", kind: "clearance", aspect: "tolerance", statements: [bad] });
  it("is one FAIL in the list and in the count; the drawn state is no check of its own then", () => {
    expect(oneVerdict([nominal, tolerance])).toEqual([tolerance]);
    expect(checksOnly([nominal, tolerance])).toEqual([tolerance]);
    const open = { ...tolerance, verdict: "INCONCLUSIVE" } as Finding, good = { ...tolerance, verdict: "PASS" } as Finding, broken = { ...nominal, verdict: "FAIL" } as Finding;
    expect(oneVerdict([nominal, open])).toEqual([open]);
    expect(oneVerdict([nominal, good])).toEqual([good]);
    expect(oneVerdict([broken, tolerance])).toEqual([broken]);
    const step = { ...tolerance, id: "operation:p/to3", requirement_id: "p/to3", procedure: "p", operation: "to3", aspect: "operation", verdicts: { nominal: "PASS", tolerance: "FAIL", overall: "FAIL" } } as Finding, its = { ...step, id: "requirement:p/to3:tolerance", aspect: "tolerance", verdicts: undefined } as Finding;
    expect(oneVerdict([nominal, tolerance, step, its])).toEqual([tolerance, step]); // a step has the verdict of both halves itself
    expect(halvesOf([step, its], step).map((h) => [h.text, h.finding.id])).toEqual([["as drawn: meets the limit", "operation:p/to3#as-drawn"], ["with tolerances: does not meet the limit", "requirement:p/to3:tolerance"]]);
    expect(oneVerdict([nominal])).toEqual([nominal]);
    const one = { ...step, id: "one" } as Finding, two = { ...step, id: "two" } as Finding; // without tolerances every finding stands for itself, whatever it is called
    expect(oneVerdict([one, two])).toEqual([one, two]);
    expect(halvesOf([nominal], nominal)).toEqual([]);
  });
  it("the drawn half of a step is an entry of its own: its own rows and numbers, always the same object", () => {
    const step = { ...tolerance, id: "operation:p/to3", requirement_id: "p/to3", procedure: "p", operation: "to3", aspect: "operation", verdicts: { nominal: "PASS", tolerance: "FAIL", overall: "FAIL" }, statements: [bad, { ...drawn, role: "other", value: 0.9, difference: 0.4 }], changes: [{ text: "tighten it" }] } as unknown as Finding;
    const its = { ...step, id: "requirement:p/to3:tolerance", aspect: "tolerance", verdicts: undefined } as Finding, all = [step, its], half = findingOf(all, "operation:p/to3#as-drawn")!;
    expect(half).toBe(halvesOf(all, step)[0].finding);
    expect(half).toBe(findingOf(all, half.id));
    expect([half.verdict, cardOf(deciding(half))?.actual, cardOf(deciding(half))?.rest, half.changes]).toEqual(["PASS", "0.900 mm", "0.400 mm", undefined]);
    expect(sentence(half, null, name)).toBe("a and b are 0.900 mm apart; 0.500 mm is needed.");
    expect(statedFinding(all, half)).toBe(step);
    expect(halvesOf(all, half).map((h) => h.finding)).toEqual([half, its]);
    expect([findingOf(all, step.id), findingOf(all, "nothing"), findingOf([nominal], "requirement:to1:nominal#as-drawn"), findingOf(all, null)]).toEqual([step, null, null, null]);
  });
  it("calls a half by words, never PASS or FAIL", () => {
    const both = (a: string, b: string) => { const x = { ...nominal, verdict: a } as Finding, y = { ...tolerance, verdict: b } as Finding; return halvesOf([x, y], y).map((h) => h.text); };
    expect(both("PASS", "FAIL")).toEqual(["as drawn: meets the limit", "with tolerances: does not meet the limit"]);
    expect(both("FAIL", "INCONCLUSIVE")).toEqual(["as drawn: does not meet the limit", "with tolerances: not settled"]);
    expect([...both("PASS", "PASS"), ...both("FAIL", "FAIL")].join()).not.toMatch(/PASS|FAIL/);
  });
  it("tells the case with its number", () => {
    expect(sentence(tolerance, null, name)).toBe("a and b are 0.450 mm apart; 0.500 mm is needed (tolerance case: t_a (x +0.250 mm)).");
  });
  it("the gap of the drawn parts is called that, and nothing is asked of it in the view", () => {
    const w = way("to3", 0, 40, { pairs: [{ id: "a", pair: AB, roles: ["limiting"], evaluated: true, requirement_mm: 0.5 }], worst: { value: 0, pair: AB, distance_mm: 0.9, overlap: false }, limiting: { value: 0, pair: AB, overlap: false } });
    const to3 = F({ kind: "move", statements: [bad, S({ role: "other", between: AB, value: 0.9, limit: 0.5, difference: 0.4, side: "spare", at: at(0) })] });
    expect(smallWord(w, to3)).toBe("Smallest gap as drawn");
    expect(smallWord(w, F({ kind: "move", aspect: "tolerance", statements: [bad] }))).toBe("Smallest gap as drawn"); // the page of the tolerance case has no drawn row, and the same way
    expect(smallWord(w, F({ kind: "move", aspect: "tolerance", verdict: "PASS", statements: [{ ...bad, status: "PASS", value: 0.6 }] }))).toBe("Smallest gap as drawn");
    expect(askedFor(to3, w, AB, { kind: "limiting", exact: true, pair: AB, mark: { value: 0 } }, 0)).toBeNull();
    expect(askedFor({ ...to3, statements: [to3.statements![1]], verdict: "PASS" } as Finding, w, AB, { kind: "limiting", exact: true, pair: AB, mark: { value: 0 } }, 0)).toBe(0.5);
  });
  it("a movement whose result has only the drawn row says which half of it holds, and no number", () => {
    const to3 = F({ kind: "move", verdicts: { nominal: "PASS", tolerance: "FAIL", overall: "FAIL" }, statements: [S({ between: AB, value: 0.9, limit: 0.5, difference: 0.4, side: "spare", at: at(0) })] });
    expect([deciding(to3), marginText(to3)]).toEqual([null, null]);
    expect(sentence(to3, null, name)).toBe("As drawn the requirement is met; with the stated tolerances it is not.");
    const told = { ...to3, statements: [bad, { ...to3.statements![0], role: "other" }] } as Finding; // as the server gives it from now on
    expect(sentence(told, null, name)).toMatch(/^a and b are 0\.450 mm apart; 0\.500 mm is needed \(tolerance case/);
  });
});
