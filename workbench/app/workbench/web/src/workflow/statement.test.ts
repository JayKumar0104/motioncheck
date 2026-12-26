/** One statement, one row of the result (rc4; browser review of rc3, B1 and B2). The boards are the reviewer's, worked out by hand from the drawing: a hole of 3.2 and a screw of 2.5, so the
 * room of the screw is 0.350 less the offset, and 0.100 is asked for. The page of rc3 held that 0.100 against the distance between board and case: a PASS read "no gap left, 0.100 mm missing",
 * and a FAIL for a seating gap of 0.3 over 0.1 read "0.200 mm to spare". The statements in test/statements.json are the server's own for these scenes; the expected words come from the
 * drawing. The lift-off past two guards is made up here: 0.3 is broken first at one of them and worst at the other. */
import { describe, expect, it } from "vitest";
import type { Finding, Motion, Statement } from "../contract";
import { findingHighlights, findingMarkers, marginText, measurePair } from "../store/logic";
import real from "../test/statements.json";
import { alsoFailing, cardOf, deciding, firstStatement, inView, leftText, limitAt, liveCard, requiredText, sameThing, sideText, spotOf, statementsOf, tellOne } from "./statement";
import { headline, helps, markText, places, sentence, stretches, stretchText } from "./story";

const name = (k: string) => k.replace(/^@1:/, "");
const PCB = "@1:pcb", CASE = "@1:case", KEYS = new Set([PCB, CASE]);
// the margin block beside the statements is the one of rc3, with the room's requirement and both parts: nothing may be told from it
const board = (key: keyof typeof real | null, verdict: string = key ? real[key].verdict : "FAIL"): Finding => ({ id: "requirement:mounts", requirement_id: "mounts", kind: "pcb_mounting", verdict, aspect: "nominal", headline: "mounts",
  parts: [PCB, CASE], faces: [], reasons: verdict === "FAIL" ? [{ code: "hole_offset", status: "FAIL", message: "the hole does not fit its mount" }] : [],
  margin: { value_mm: 0.3, requirement_mm: 0.1, margin_mm: 0.2, pair: [PCB, CASE], kind: "evaluated" }, ...(key ? { statements: real[key].statements } : {}) }) as unknown as Finding;
const OK = board("board_ok"), SHIFT = board("board_shift"), HIGH = board("board_high");
const S = (o: Partial<Statement>): Statement => ({ row: "r", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: null, of: null, value: null, unit: "mm", at_most: false, overlap: null, overlap_mm: null,
  limit: null, sense: "min", difference: null, side: null, at: null, point_mm: null, points_mm: null, scenario: null, ...o });

describe("a board on its mounts", () => {
  it("holds a quantity against its own limit, and says which one it is", () => {
    expect(sentence(OK, null, name)).toBe("Hole at (−15.00, 0.00), room for the screw in its hole: 0.350 mm; at least 0.100 mm is needed.");
    expect(sentence(SHIFT, null, name)).toBe("Hole at (−14.40, 0.00), room for the screw in its hole: −0.250 mm; at least 0.100 mm is needed.");
    expect(sentence(HIGH, null, name)).toBe("Hole at (−15.00, 0.00), gap between the board and its mount: 0.300 mm; at most 0.100 mm is allowed.");
    for (const f of [OK, SHIFT, HIGH]) expect(sentence(f, null, name)).not.toMatch(/\bapart\b|\btouch|overlap|no gap/i);
  });
  it("on the card: the same three numbers, and too much is not called missing", () => {
    expect(cardOf(deciding(OK))).toEqual({ what: "Room for the screw in its hole", actual: "0.350 mm", required: "at least 0.100 mm", rest: "0.250 mm", restName: "To spare", short: false });
    expect(cardOf(deciding(SHIFT))).toEqual({ what: "Room for the screw in its hole", actual: "−0.250 mm", required: "at least 0.100 mm", rest: "0.350 mm", restName: "Missing", short: true });
    expect(cardOf(deciding(HIGH))).toEqual({ what: "Gap between the board and its mount", actual: "0.300 mm", required: "at most 0.100 mm", rest: "0.200 mm", restName: "Too much", short: true });
  });
  it("what else is not met stands by itself, each with its own limit", () => {
    expect(alsoFailing(OK, name)).toEqual([]);
    expect(alsoFailing(SHIFT, name)).toEqual([
      "Hole at (−14.40, 0.00), offset of the mount from the hole: 0.600 mm; at most 0.250 mm is allowed",
      "Hole at (15.60, 0.00), room for the screw in its hole: −0.250 mm; at least 0.100 mm is needed",
      "Hole at (15.60, 0.00), offset of the mount from the hole: 0.600 mm; at most 0.250 mm is allowed"]);
    expect(alsoFailing(HIGH, name)).toEqual(["Hole at (15.00, 0.00), gap between the board and its mount: 0.300 mm; at most 0.100 mm is allowed"]);
  });
  it("nothing is measured on the model beside a limit that is not one of a gap between two parts", () => {
    for (const f of [OK, SHIFT, HIGH]) expect(measurePair(f, null, KEYS)).toBeNull(); // the gap under a board has two parts, too, but the closest distance of the two is another quantity
    const gap = { ...OK, kind: "clearance", statements: [S({ between: [PCB, CASE], value: 0.35, limit: 0.1, difference: 0.25, side: "spare" })] } as Finding;
    expect(measurePair(gap, null, KEYS)).toEqual([PCB, CASE]);
  });
  it("in the list: what is left of its own limit", () => {
    expect([OK, SHIFT, HIGH].map(marginText)).toEqual(["+0.250 mm", "−0.350 mm", "−0.200 mm"]);
  });
  it("the mark stands at the place of its own row and gives its number; without one there is no other place for it", () => {
    expect(findingMarkers(HIGH, null, null, name)).toMatchObject([{ xyz_mm: [-15, -1.62, 0.3], kind: "failure", label: "Gap between the board and its mount: 0.300 mm" }]);
    const far = { ...HIGH, where: { xyz_mm: [1, 2, 3], json_path: "x" }, statements: [{ ...deciding(HIGH)!, point_mm: null }] } as unknown as Finding;
    expect([findingMarkers(far, null, null, name), spotOf(far, null)]).toEqual([[], undefined]); // the place of another row is not this one's
    expect(findingHighlights(OK, null, KEYS).filter((h) => h.face_index === undefined).map((h) => h.solid).sort()).toEqual([CASE, PCB]);
  });
  it("an angle is in degrees, a number of holes has no unit", () => {
    expect(cardOf(S({ quantity: "hole_angle", says: "tilt of the mount against the hole", unit: "deg", value: 0.8, limit: 0.5, sense: "max", difference: 0.3, side: "missing" }))).toMatchObject({ actual: "0.800°", required: "at most 0.500°", rest: "0.300°", restName: "Too much" });
    const holes = S({ quantity: "hole_count", says: "mounting holes found", unit: "count", value: 3, limit: 4, sense: "min", difference: 1, side: "missing" });
    expect(cardOf(holes)).toMatchObject({ actual: "3", required: "at least 4", rest: "1", restName: "Missing" });
    expect([tellOne(holes, name), leftText(holes)]).toEqual(["Mounting holes found: 3, at least 4 asked for", "−1"]);
    expect(leftText({ ...holes, value: 5, sense: "max", difference: 1 })).toBe("−1");
  });
});

// the independent test set C, run on rc3: boards with four holes, of which one is bad. The result's own place beside them is the first hole, which is good
describe("one bad hole among four", () => {
  const hole = (o: Partial<Statement>) => S({ role: "other", quantity: "hole_offset", says: "offset of the mount from the hole", of: "bh2", value: 0, limit: 0.25, sense: "max", difference: 0.25, side: "spare", ...o });
  const f = { ...board(null), where: { xyz_mm: [5, 65, 10], json_path: "x" }, statements: [hole({ role: "deciding", status: "FAIL", value: 0.3, difference: 0.05, side: "missing", point_mm: [55.3, 65, 10] }), hole({ point_mm: [5, 65, 10] }), hole({ point_mm: [5, 95, 10] }),
    S({ role: "other", quantity: "screw_room", says: "room for the screw in its hole", of: "bh2", value: 0.05, limit: 0.02, difference: 0.03, side: "spare", point_mm: [55.3, 65, 10] })] } as unknown as Finding;
  it("place, mark and words are the bad hole's; its offset has its own limit, not the room's", () => {
    expect(spotOf(f, null)?.xyz_mm).toEqual([55.3, 65, 10]);
    expect(findingMarkers(f, null, null, name)).toMatchObject([{ xyz_mm: [55.3, 65, 10], label: "Offset of the mount from the hole: 0.300 mm" }]);
    expect(sentence(f, null, name)).toBe("bh2 at (55.30, 65.00, 10.00), offset of the mount from the hole: 0.300 mm; at most 0.250 mm is allowed.");
    expect(cardOf(deciding(f))).toMatchObject({ actual: "0.300 mm", required: "at most 0.250 mm", rest: "0.050 mm", restName: "Too much" });
  });
  it("a gap at rest keeps the recorded place, which is its own", () => {
    const g = { ...f, kind: "clearance", where: { xyz_mm: [10.3, 2, 2], mover_xyz_mm: [10, 2, 2], json_path: "x" }, statements: [S({ status: "FAIL", between: [PCB, CASE], value: 0.3, limit: 0.5, point_mm: [10.3, 2, 2] })] } as unknown as Finding;
    expect(spotOf(g, null)).toBe(g.where);
    expect(spotOf({ ...g, statements: undefined }, null)).toBe(g.where);
  });
  it("one advice for four holes is given once", () => {
    for (const pair of [null, [PCB, CASE]]) {
      const four = [1, 2, 3, 4].map((i) => ({ item: `hole:${i}`, pair, text: "close the 0.30 mm gap under the board at bh3", amount_mm: null, checker_mm: null }));
      expect(helps({ ...f, changes: four } as unknown as Finding, null, name).map((h) => h.text)).toEqual(["close the 0.30 mm gap under the board at bh3"]);
    }
    const two = [G1, G2].map((pair) => ({ item: pair.join(" | "), pair, text: "open that gap by 0.100 mm", amount_mm: null }));
    expect(helps({ ...f, changes: two } as unknown as Finding, null, name)).toHaveLength(2); // two pairs of parts stay two
  });
});

describe("without the row there is no number", () => {
  it("a result without statements: the verdict and the checker's reason, nothing from its margin block", () => {
    const old = board(null);
    expect(statementsOf(old)).toEqual([]);
    expect(sentence(old, null, name)).toBe("The hole does not fit its mount.");
    expect(sentence(board(null, "PASS"), null, name)).toBe("The requirement is met.");
    expect([marginText(old), measurePair(old, null, KEYS)]).toEqual([null, null]);
  });
  it("what a row does not have is left out, never taken from another one", () => {
    expect(cardOf(S({ value: 0.3 }))).toEqual({ what: null, actual: "0.300 mm", required: null, rest: null, restName: null, short: null });
    expect(cardOf(S({ limit: 0.3 }))).toBeNull(); // every pair was left out by its box: a limit was asked for, and nothing was measured
    expect(tellOne(S({ between: [PCB, CASE], value: 0.3 }), name)).toBe("pcb and case are 0.300 mm apart");
  });
  it("a row that is not whole is dropped, not repaired", () => {
    const good = S({ value: 0.35 });
    expect(statementsOf({ ...OK, statements: [null, 5, { says: "x" }, { ...good, value: "0.2" }, { ...good, between: ["one"] }, { ...good, sense: "about" }, good] } as unknown as Finding)).toEqual([good]);
    expect(statementsOf({ ...OK, statements: "x" } as unknown as Finding)).toEqual([]);
  });
});

describe("a gap between two parts", () => {
  const gap = (o: Partial<Statement>) => S({ between: [PCB, CASE], limit: 0.5, ...o });
  it("in words and on the card, as ever", () => {
    expect(tellOne(gap({ value: 0.2, difference: 0.3, side: "missing" }), name)).toBe("pcb and case are 0.200 mm apart; 0.500 mm is needed");
    expect(tellOne(gap({ value: 0.8, at_most: true, difference: 0.3, side: "spare" }), name)).toBe("pcb and case are at most 0.800 mm apart; 0.500 mm is needed");
    expect(tellOne(gap({ value: 0, overlap: false }), name)).toBe("pcb and case touch, or are at most 0.0001 mm apart; 0.500 mm is needed between them");
    expect(cardOf(gap({ value: 0.2, difference: 0.3, side: "missing" }))).toEqual({ what: null, actual: "0.200 mm", required: "0.500 mm", rest: "0.300 mm", restName: "Missing", short: true });
  });
  it("values that differ are written so that they differ", () => {
    expect(cardOf(gap({ value: 0.2999, limit: 0.3, difference: 0.0001, side: "missing" }))).toMatchObject({ actual: "0.2999 mm", required: "0.3000 mm", rest: "0.0001 mm" });
  });
  it("where the parts overlap no difference is told", () => {
    const f = { ...OK, verdict: "FAIL", statements: real.contact5.statements } as unknown as Finding;
    expect(cardOf(deciding(f))).toEqual({ what: null, actual: "overlap", required: "0.900 mm", rest: null, restName: null, short: true });
    expect(marginText(f)).toBe("overlap");
    // it is said of the two parts on this way, wherever the overlap was measured; of other parts it is not
    const view = { kind: "limiting", exact: true, pair: ["@1:block", "@1:shelf"], mark: { value: 22 } };
    expect([inView(f, view), inView(f, { ...view, pair: [PCB, CASE] })]).toEqual([deciding(f), null]);
  });
  it("an interference check asks for no number", () => {
    const [bad, good] = [gap({ value: 0, overlap: true, limit: 0, difference: 0, side: "missing" }), gap({ value: 1, overlap: false, limit: 0, difference: 1, side: "spare" })];
    expect([tellOne(bad, name), tellOne(good, name)]).toEqual(["pcb and case overlap", "pcb and case are 1.000 mm apart"]);
    expect([cardOf(bad), cardOf(good)]).toMatchObject([{ actual: "overlap", required: "no overlap", rest: null, short: true }, { actual: "1.000 mm", required: "no overlap", rest: null, short: false }]);
  });
});

// a block 10 high rests at z 2 and is lifted 40: guard_1, 0.25 beside its way, is met from 5 on, guard_2, 0.1 beside it, from 15 to 30; 0.3 is needed, near the seat 0.04
const G1 = ["@1:block", "@1:guard_1"], G2 = ["@1:block", "@1:guard_2"], SEAT = ["@1:block", "@1:plate"];
const lift = { id: "motion:checks/lift", finding_id: "operation:checks/lift", kind: "translation", moving: ["@1:block"], param: { name: "t", unit: "mm", min: 0, max: 40, convention: "" }, witness_poses: [],
  limits: [{ lo: 0, hi: 0.5, mm: 0.04, against: "base" }, { lo: 0.5, hi: 40, mm: 0.3, against: "base" }, { lo: 0, hi: 40, mm: 0.3, against: "others" }],
  tracks: { sampled: [], certified: [{ kind: "violation", lo: 4.84, hi: 20.16, pair: G1, requirement_mm: 0.3 }, { kind: "violation", lo: 14.72, hi: 30.28, pair: G2, requirement_mm: 0.3 }] },
  first_failure: { value: 4.84, pair: G1, pair_id: "p1", kind: "below minimum clearance" }, limiting: { value: 15, pair: G2, pair_id: "p2", distance_mm: 0.1 }, worst: { value: 15, pair: G2, pair_id: "p2", distance_mm: 0.1 } } as unknown as Motion;
const s1 = S({ row: "result.first_failure", role: "first", status: "FAIL", between: G1, value: 0.295, limit: 0.3, difference: 0.005, side: "missing", at: { param: "t", value: 4.84, unit: "mm" }, point_mm: [5, 0, 16.84] });
const s2 = S({ row: "result.limiting", status: "FAIL", between: G2, value: 0.1, limit: 0.3, difference: 0.2, side: "missing", at: { param: "t", value: 15, unit: "mm" }, point_mm: [-5, 0, 27] });
// the margin block has the seat's floor and the first pair: rc3 would have put them beside the second pair's distance
const LIFT = { id: "operation:checks/lift", requirement_id: "checks/lift", kind: "lift_off", aspect: "operation", verdict: "FAIL", headline: "", parts: G1, faces: [], reasons: [], motion_id: lift.id, floor_mm: 0.3, statements: [s2, s1],
  margin: { value_mm: 0.1, requirement_mm: 0.04, margin_mm: -0.2, pair: G1, stage: "near_seat" } } as unknown as Finding;

describe("a lift-off whose first violation is not its smallest gap", () => {
  const { first, smallest } = places(LIFT, lift);
  it("each place has its own row: parts, place and number", () => {
    expect([firstStatement(LIFT), deciding(LIFT)]).toEqual([s1, s2]);
    expect([inView(LIFT, first), inView(LIFT, smallest)]).toEqual([s1, s2]);
    expect(inView(LIFT, { ...smallest!, exact: false })).toBeNull(); // between two recorded places no recorded number holds
    expect(inView({ ...LIFT, statements: [s1] } as Finding, smallest)).toBeNull(); // and never the other place's
    expect(headline(LIFT, lift, name)).toBe("block comes within 0.100 mm of guard_2 at 15.00 mm. The first violation is block to guard_1 at 4.84 mm.");
    expect(markText(LIFT, lift, smallest, 15, "Smallest measured gap").what).toBe("Smallest measured gap: 0.100 mm");
    expect(markText(LIFT, lift, first, 4.84, "First violation").what).toBe("First violation: 0.295 mm");
  });
  it("the server's own two rows of such a scene", () => {
    const f = { ...LIFT, statements: real.steps.statements } as unknown as Finding;
    expect([deciding(f), firstStatement(f)].map((s) => [cardOf(s)!.actual, s!.at!.value])).toEqual([["0.100 mm", 18], ["0.295 mm", 7.84375]]);
  });
  it("a limit is that of the pair at this position, or none", () => {
    expect([limitAt(lift, G1, 3), limitAt(lift, SEAT, 7), limitAt(lift, null, 7), limitAt(null, G1, 0)]).toEqual([0.3, 0.3, null, null]);
    expect([limitAt(lift, SEAT, 0.2), limitAt(lift, G1, 0.2), limitAt(lift, SEAT, 0.5)]).toEqual([null, null, null]); // near the seat two limits hold, for two kinds of parts: the page does not choose
    const slide = { ...lift, limits: undefined, pairs: [{ id: "p1", pair: G1, roles: [], evaluated: true, requirement_mm: 0.7, json_path: "" }] } as unknown as Motion;
    expect([limitAt(slide, G1, 3), limitAt(slide, G2, 3)]).toEqual([0.7, null]); // another pair's row says nothing about this one
  });
  it("the stretches carry the limit of their own row; without one they give no number", () => {
    const say = (m: Motion) => stretches(m, LIFT).map((s) => stretchText(m, s, name));
    expect(say(lift)).toEqual(["block is closer than 0.300 mm to guard_1 from 4.84 to 20.16 mm", "block is closer than 0.300 mm to guard_2 from 14.72 to 30.28 mm"]);
    const near = { ...lift, tracks: { sampled: [], certified: [{ kind: "violation", lo: 0.1, hi: 0.4, pair: SEAT, requirement_mm: 0.04 }, { kind: "violation", lo: 2, hi: 3, pair: SEAT, requirement_mm: null }] } } as unknown as Motion;
    expect(say(near)).toEqual(["block is closer than 0.040 mm to plate from 0.10 to 0.40 mm", "block is closer than allowed to plate from 2.00 to 3.00 mm"]);
  });
  it("what is measured now stands beside the limit of this pair here, or beside none", () => {
    const now = (mm: number, overlap = false) => ({ distance_mm: mm, exact: true, overlap }) as never;
    expect(liveCard(now(0.25), limitAt(lift, G1, 8))).toEqual({ what: null, actual: "0.250 mm", required: "0.300 mm", rest: "0.050 mm", restName: "Missing", short: true });
    expect(liveCard(now(0.4), 0.3)).toMatchObject({ rest: "0.100 mm", restName: "To spare", short: false });
    expect(liveCard(now(0.2999996), 0.3)).toMatchObject({ rest: null, restName: null, short: null }); // less than the server can tell apart
    expect(liveCard(now(0.25), null)).toEqual({ what: null, actual: "0.250 mm", required: null, rest: null, restName: null, short: null });
    expect(liveCard(now(0, true), 0.3)).toMatchObject({ actual: "overlap", required: "0.300 mm", rest: null, short: true });
    expect(liveCard(now(0), 0.3)).toMatchObject({ actual: "touching, or at most 0.0001 mm apart", rest: "0.300 mm", restName: "Missing", short: true });
  });
  it("a passing one tells the smallest gap with its own parts and place", () => {
    const pass = { ...LIFT, verdict: "PASS", statements: [{ ...s2, status: "PASS", limit: 0.05, difference: 0.05, side: "spare" }] } as Finding;
    const clear = { ...lift, first_failure: undefined, tracks: { certified: [], sampled: [] } } as unknown as Motion;
    expect(sentence(pass, clear, name)).toBe("block keeps the room that is needed. The smallest measured gap is 0.100 mm, block to guard_2 at 15.00 mm; 0.050 mm is needed.");
    expect(sentence({ ...pass, statements: [] }, clear, name)).toBe("The requirement is met.");
  });
});

it("an amount without the depth of the overlap is not said to reach the minimum", () => {
  const f = (checker_mm: number | null) => ({ ...LIFT, changes: [{ item: "x", pair: G2, text: "Open that gap by 0.300 mm and by the depth of the overlap.", amount_mm: null, checker_mm }] }) as unknown as Finding;
  expect([null, 0.3].map((x) => helps(f(x), lift, name).find((h) => h.text)!.amount)).toEqual([null, "minimum"]);
});

describe("two results side by side", () => {
  const [ok, high] = [deciding(OK)!, deciding(HIGH)!];
  it("each side has its own quantity and its own limit", () => {
    expect([sideText(ok, "PASS"), sideText(high, "FAIL")]).toEqual(["Room for the screw in its hole, hole at (−15.00, 0.00): 0.350 mm, at least 0.100 mm", "Gap between the board and its mount, hole at (−15.00, 0.00): 0.300 mm, at most 0.100 mm"]);
    expect([sameThing(ok, high), requiredText(ok, high)]).toEqual([false, null]);
  });
  it("a changed requirement names both values", () => {
    const gap = (limit: number, value: number) => S({ between: G1, value, limit, difference: Math.abs(value - limit), side: value < limit ? "missing" : "spare" });
    const bad = { ...gap(0.5, 0.3), status: "FAIL" };
    expect(requiredText(gap(0.5, 0.3), gap(0.1, 0.3))).toBe("0.500 mm before, 0.100 mm after");
    expect(requiredText(gap(0.5, 0.3), gap(0.5, 0.8))).toBe("0.500 mm");
    expect(requiredText(gap(0.5, 0.3), { ...gap(0, 0.3) })).toBe("0.500 mm before, no overlap after");
    expect([requiredText(null, gap(0.1, 0.3)), requiredText(null, null)]).toEqual(["0.100 mm after", null]);
    expect([sideText(bad, "FAIL"), sideText(gap(0.1, 0.3), "PASS"), sideText(null, "PASS")]).toEqual(["0.200 mm missing", "0.200 mm to spare", null]);
    // drawn it has room, with its tolerances it fails: "to spare" does not stand beside that FAIL
    expect([sideText(gap(0.1, 0.3), "FAIL"), sideText(bad, "PASS"), sideText(gap(0.1, 0.3), "INCONCLUSIVE")]).toEqual([null, null, "0.300 mm measured, no answer"]);
    expect([sameThing(gap(0.5, 0.3), gap(0.1, 0.3)), sameThing(gap(0.5, 0.3), { ...gap(0.5, 0.3), between: G2 })]).toEqual([true, false]);
  });
});

describe("what would help", () => {
  it("never calls a hole that does not fit too close", () => {
    const f = { ...SHIFT, changes: [{ item: "hole_1", pair: [PCB, CASE], text: "Move the board by 0.600 mm along X.", amount_mm: null }, { item: "hole_2", pair: [PCB, CASE], text: null }] } as unknown as Finding;
    expect(helps(f, null, name).map((h) => h.still)).toEqual([null, null]);
  });
});
