/** Audit of rc3, findings 4 and 5. Two cubes 0.0000004 mm apart: the record rounds the distance to 0, with no volume and neither inside the other. FAIL is right, "overlap" is
 * not, and neither is "no gap". Only a common volume, or one part inside the other, is an overlap; the server says which. A 0 alone says "touching, or at most ... apart". */
import { describe, expect, it } from "vitest";
import type { Finding, Measurement, Motion } from "../contract";
import { fmtGap, fmtSpan, overlapOf, zeroText } from "../format";
import { closest, previewText } from "../authoring/sample";
import { motion as slide, oneRow } from "../test/motionFixture";
import { readingText } from "../ui/dock/chartText";
import { pairLines, type PairEntry } from "./pairs";
import { cardOf, deciding, liveCard } from "./statement";
import { firstWord, headline, markText, sentence, smallWord } from "./story";

const PAIR = ["@1:part", "@1:wall"], name = (k: string) => k.slice(3);
const NEAR = "touching, or at most 0.0001 mm apart", OPEN = "touching, overlapping, or at most 0.0001 mm apart";
const WRONG = /overlap|no gap|0\.000 mm|in the same place|runs into/i;
const at = (o: object = {}) => ({ distance_mm: 0, a: { solid: PAIR[0] }, b: { solid: PAIR[1] }, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 0], exact: true, posed: false, method: "", note: "", ...o }) as unknown as Measurement;
const flint = (overlap?: boolean | null): Finding => oneRow({ id: "f", kind: "clearance", verdict: "FAIL", aspect: "nominal", requirement_id: "gap", parts: PAIR, faces: [], reasons: [{ code: "below_minimum", message: "" }] } as unknown as Finding,
  { value_mm: 0, requirement_mm: 0.5, margin_mm: -0.5, pair: PAIR, overlap });

describe("a distance of 0", () => {
  it("is an overlap only with a witness of it", () => {
    expect([zeroText(true), zeroText(false), zeroText(null), zeroText(undefined)]).toEqual(["overlap", NEAR, OPEN, OPEN]);
    expect([fmtGap(0, false), fmtGap(4e-7, false), fmtGap(0, true), fmtGap(0.2, true), fmtGap(0.2, null)]).toEqual([NEAR, NEAR, "overlap", "0.200 mm", "0.200 mm"]);
    expect([at({ overlap: true }), at({ overlap: false }), at({ common_volume_mm3: 1.8 }), at(), at({ distance_mm: 0.2 })].map(overlapOf)).toEqual([true, false, null, null, null]); // the server says it; the page has no rule of its own for a volume
  });
  it("on the card: measured now, and as recorded", () => {
    const card = (m: Measurement | null, overlap?: boolean | null) => (m ? liveCard(m, 0.5) : cardOf(deciding(flint(overlap))))!;
    expect(card(at({ distance_mm: 4e-7, overlap: false }))).toMatchObject({ actual: NEAR, required: "0.500 mm", rest: "0.500 mm", short: true });
    expect(card(null, false)).toMatchObject({ actual: NEAR, required: "0.500 mm" });
    expect(card(null, null).actual).toBe(OPEN);
    expect(card(null, true)).toMatchObject({ actual: "overlap", rest: null, short: true });
    expect(card(at({ overlap: true, common_volume_mm3: 8 }))).toMatchObject({ actual: "overlap", rest: null });
    expect(JSON.stringify([card(at({ overlap: false })), card(null, false)])).not.toMatch(WRONG);
  });
  it("in the sentence", () => {
    expect(sentence(flint(false), null, name)).toBe("part and wall touch, or are at most 0.0001 mm apart; 0.500 mm is needed between them.");
    expect(sentence(flint(null), null, name)).toBe("part and wall touch, overlap, or are at most 0.0001 mm apart; 0.500 mm is needed between them.");
    expect(sentence(flint(true), null, name)).toBe("part and wall overlap; 0.500 mm is needed between them.");
  });
  it("on a way: the places, the heading, the mark and the line over the plot", () => {
    const m = (o: object = {}, kind = "below minimum clearance"): Motion => ({ ...slide(), moving: [PAIR[0]], tracks: { certified: [], sampled: [] }, curve: undefined, pairs: undefined, first_failure: { value: 2, distance_mm: 0, kind, pair: PAIR, ...o }, worst: { value: 3, distance_mm: 0, pair: PAIR, ...o }, limiting: undefined }) as unknown as Motion;
    expect([firstWord(m()), smallWord(m()), smallWord(m({ overlap: false })), smallWord(m({ overlap: true })), firstWord(m({ overlap: true })), firstWord(m({}, "interference"))]).toEqual(["First violation", "Smallest measured gap", "Smallest measured gap", "No gap left", "First contact", "First contact"]);
    const f = { ...flint(false), motion_id: slide().id } as Finding;
    f.statements![0].at = { param: "s", value: 3, unit: "mm" };
    expect(headline(f, m({ overlap: false }), name)).toMatch(/^part and wall touch, or are at most 0\.0001 mm apart, at /);
    const view = { kind: "worst", exact: true, pair: PAIR, mark: { value: 3, distance_mm: 0, overlap: false, pair: PAIR } } as never;
    expect(markText(f, m(), view, 3, "Smallest measured gap").what).toBe(`Smallest measured gap: ${NEAR}`);
    const reading = (overlap: boolean | null, states: string[] = []) => readingText(m(), { at: 3, pair: PAIR, measured: { at: 3, mm: 0, above: false, limit: null, overlap }, guaranteed: null, required: 0.5, missing: null, states } as never);
    expect(reading(false).find((x) => x.label === "Measured")!.value).toBe(NEAR);
    expect(JSON.stringify(reading(false))).not.toMatch(WRONG);
    expect(JSON.stringify(reading(true))).toMatch(/overlap/);
  });
  it("in a comparison: the depth that a margin seems to give is no witness", () => {
    const line = (overlap?: boolean | null, margin_mm = -0.5) => pairLines([{ item: "x", pair: PAIR, requirement_mm: 0.5, before: { value_mm: 0, margin_mm, status: "FAIL", overlap }, after: { value_mm: 0.7, margin_mm: 0.2, status: "PASS" }, roles: ["failed_before"] } as PairEntry])[0];
    expect([line(false).before, line(null).before, line(undefined, -0.8).before, line(true).before]).toEqual([NEAR, OPEN, OPEN, "overlap"]);
    expect(line(false).change).toBeNull();
  });
  it("in the preview of a form", () => {
    const points = [{ value: 0, distance_mm: 0, pair: PAIR, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 0], overlap: false }] as never, g = { status: "done", points, proven: true, model: "m" } as never;
    expect(closest(points)).toBeTruthy();
    expect(previewText(g, 1, 0.5, " mm", name).closest).toBe(`part to wall: ${NEAR}, you ask for 0.500 mm`);
  });
});

it("a bracket holds the true place: widened by what six decimals can hide, and rounded outward (finding 5)", () => {
  // the crossing at 0.2073496 lies outside the recorded [0.207350, 0.208984] by 0.0000004
  expect(fmtSpan([0.20735, 0.208984], "mm", 6)).toEqual(["0.207349 mm", "0.208985 mm"]);
  expect(fmtSpan([0.20735, 0.208984], "mm")).toEqual(["0.207 mm", "0.209 mm"]);
  expect(fmtSpan([0.2, 0.3], "mm")).toEqual(["0.199 mm", "0.301 mm"]); // 0.2 may be 0.1999995
  // a place lies on the way: where the way begins or ends, nothing is widened beyond it (test set C: "to 8.01 mm" of 8.000)
  expect(fmtSpan([0, 0], "mm", 3, [0, 6])).toEqual(["0.000 mm", "0.001 mm"]);
  expect(fmtSpan([7.9995, 8], "mm", 3, [0, 8])).toEqual(["7.999 mm", "8.000 mm"]);
  expect(fmtSpan([-20, -19.5], "mm", 2, [-20, 0.5])[0]).toMatch(/^.20\.00 mm$/);
  expect(fmtSpan([0.20735, 0.208984], "deg", 6).join()).toMatch(/0\.207349.*0\.208985/);
  for (const [a, b] of [[0.20735, 0.208984], [1.2345, 1.2345], [17.039585, 17.040161]]) { const [lo, hi] = fmtSpan([a, b], "mm").map((x) => parseFloat(x)); expect(lo).toBeLessThanOrEqual(a - 5e-7); expect(hi).toBeGreaterThanOrEqual(b + 5e-7); }
});
