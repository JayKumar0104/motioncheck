/** What a finding says to a designer. The lamp's numbers come from lanes/mcux/e2e/EXPECTED.md (derived by hand before the first run): a battery
 * pack lifted 40 mm past a rib that is 0.2 mm away, where 0.5 mm are asked for. */
import { describe, expect, it } from "vitest";
import type { Finding, Measurement, Motion } from "../contract";
import { doc, LID, motion, oneRow, PLUG } from "../test/motionFixture";
import { cardOf, deciding, inView, limitAt, liveCard } from "./statement";
import { betweenText, markText, coverText, firstWord, foundText, headline, helps, openText, overlapFacts, places, sentence, smallWord, sourceNow, sourceOf, spanText, stretches, wayText, stretchText } from "./story";

const name = (k: string) => k.replace(/^@1:/, "");
const PAIR = ["@1:battery_pack", "@1:retaining_rib"];
const iv = (kind: string, lo: number, hi: number, pair = PAIR) => ({ kind, lo, hi, pair, scope: "operation", json_path: "x" });
const lamp = (certified: object[], extra: Partial<Motion> = {}) =>
  ({ ...motion({ first: { pair: PAIR, profile: [[0, 1]], at: 3.547363 }, limiting: { pair: PAIR, profile: [[4, 0.2]], at: 4, mm: 0.2 }, others: [] }),
    param: { name: "s", unit: "mm", min: 0, max: 40, convention: "" }, tracks: { certified, sampled: [] }, ...extra }) as unknown as Motion;
/** `at`: where the smallest gap was recorded. The statement says what the margin block says: the server writes both from one row (rc4). */
const failed = ({ margin, ...o }: Partial<Finding> = {}, at: number | null = 4) => {
  const f = oneRow({ ...doc().findings[0], statements: undefined, verdict: "FAIL", kind: "move", parts: PAIR, ...o, margin: undefined } as Finding, margin ?? { value_mm: 0.2, requirement_mm: 0.5, margin_mm: -0.3, pair: PAIR });
  return { ...f, statements: f.statements!.map((s) => ({ ...s, at: at === null ? null : { param: "s", value: at, unit: "mm" as const } })) } as Finding;
};
const measured = (o: Partial<Measurement> = {}) => ({ distance_mm: 0.2, exact: true, posed: true, ...o }) as Measurement;

describe("the sentence of a finding", () => {
  it("says which parts, how close, where on the way and how long the way is", () => {
    const m = lamp([iv("violation", 3.547363, 20.452637)]);
    expect(sentence(failed(), m, name)).toMatch(/^battery_pack is closer than \d\.\d+ mm to retaining_rib from 3\.55 to 20\.45 mm, over a 40\.00 mm move\.$/);
  });
  it("tells an overlap from a gap that is too small, the overlap first, wherever it is on the way", () => {
    const m = { ...motion(), tracks: { ...motion().tracks, certified: [iv("violation", 1.7, 8.2, PLUG), iv("violation", 9.7, 18.3, LID), iv("interference", 10, 18, LID)] } } as unknown as Motion;
    const w = sentence(failed({ parts: LID }), m, name);
    expect(w).toMatch(/^lid runs into boss from 10\.00 to 18\.00 mm, and is closer than 0\.300 mm from 9\.70 to 18\.30 mm; also plug is closer than 0\.300 mm to boss from 1\.70 to 8\.20 mm/);
  });
  it("counts what it leaves out", () => {
    const many = [1, 5, 9, 13].map((x) => iv("violation", x, x + 1));
    expect(sentence(failed(), lamp(many), name)).toContain("and 2 more places");
  });
  it("at rest: how far apart and how far it should be; no way", () => {
    expect(sentence(failed(), null, name)).toBe("battery_pack and retaining_rib are 0.200 mm apart; 0.500 mm is needed.");
  });
  it("never calls something that was not settled a pass", () => {
    const f = failed({ verdict: "INCONCLUSIVE", reasons: [{ code: "near_threshold", status: "INCONCLUSIVE", message: "within the band" }] });
    expect(sentence(f, null, name)).toMatch(/could not settle.*within the band.*not a pass/);
  });
  it("a smallest gap that is only an upper bound is called at most", () => {
    const f = failed({ verdict: "PASS", margin: { value_mm: 0.8, requirement_mm: 0.5, margin_mm: 0.3, pair: PAIR, upper_bound: true } });
    expect(sentence(f, lamp([]), name)).toContain("at most 0.800 mm, battery_pack to retaining_rib at 4.00 mm");
    expect(sentence(f, null, name)).toContain("at most 0.800 mm");
  });
});

describe("the parts of the way", () => {
  it("an overlap belongs to the stretch it lies in, and what was not settled beside it is said with it, not as a place of its own", () => {
    const s = stretches(lamp([iv("unproved", 9.6, 9.7), iv("violation", 9.7, 18.3), iv("interference", 10, 18), iv("violation", 9.7, 18.3)]));
    expect(s).toEqual([{ from: 9.7, to: 18.3, kind: "overlap", pair: PAIR, overlap: [10, 18], open: [[9.6, 9.7]], required: 0.3 }]);
    expect(openText(lamp([]), s[0])).toMatch(/^not settled from 9\.60 to 9\.70 mm: neither proven clear nor a violation$/);
  });
  it("what stands open by itself, or for another pair, is told", () => {
    const s = stretches(lamp([iv("violation", 1, 2), iv("unproved", 1.9, 2.1, LID), iv("unproved", 30, 31)]));
    expect(s.map((x) => [x.kind, x.from])).toEqual([["close", 1], ["open", 1.9], ["open", 30]]);
  });
  it("a way that does not begin at 0 is counted from its start", () => {
    const m = lamp([], { param: { name: "s", unit: "mm", min: -27, max: 0, convention: "" } });
    expect(wayText(m, -25.294922)).toBe("1.71 mm after the start");
    expect(spanText(m, -24.998047, -13.001953)).toBe("from 2.00 to 14.00 mm");
  });
});

describe("the three numbers", () => {
  it("actual, required and missing, as derived for the lamp", () => {
    expect(cardOf(deciding(failed()))).toMatchObject({ actual: "0.200 mm", required: "0.500 mm", rest: "0.300 mm", restName: "Missing", short: true });
    expect(liveCard(measured(), 0.5)).toMatchObject({ actual: "0.200 mm", required: "0.500 mm", rest: "0.300 mm", restName: "Missing", short: true });
  });
  it("never print a gap that is too small like the one that is needed", () => {
    for (const less of [0.1, 0.001, 0.00001, 0.000002]) {
      const g = liveCard(measured({ distance_mm: 0.3 - less }), 0.3);
      expect(g.short).toBe(true);
      expect(g.actual).not.toBe(g.required);
    }
  });
  it("claim neither missing nor to spare below what a measurement can tell apart", () => {
    const g = liveCard(measured({ distance_mm: 0.2999996 }), 0.3);
    expect([g.short, g.rest, g.restName]).toEqual([null, null, null]);
  });
  it("say exact only when the server has proven it", () => {
    expect(sourceNow(measured())).toContain("exact");
    const near = measured({ exact: false, at_least_mm: 0.1 });
    expect(sourceNow(near)).toMatch(/not proven/);
    expect(sourceNow(near)).not.toMatch(/\bexact\b/);
    expect(liveCard(near, 0.5).actual).toBe("at most 0.200 mm");
    expect(sourceOf(deciding(failed({ margin: { value_mm: 0.2, requirement_mm: 0.5, margin_mm: -0.3, pair: PAIR, upper_bound: true } }))!)).toContain("upper bound");
  });
  it("an overlap has no missing figure: the checker's correction is for the whole stretch, not for this position", () => {
    const fix = failed({ margin: { value_mm: 0, requirement_mm: 0.3, margin_mm: -0.6, basis: "suggested_change", overlap: true, pair: PAIR } }), now = measured({ distance_mm: 0, common_volume_mm3: 1.8, overlap: true });
    for (const g of [cardOf(deciding(fix)), liveCard(now, 0.3)]) {
      expect(g).toMatchObject({ actual: "overlap", required: "0.300 mm", rest: null, short: true });
      expect(JSON.stringify(g)).not.toContain("0.600");
    }
    expect([sourceNow(now), sourceOf(deciding(fix)!)].join()).not.toMatch(/exact/); // nothing was measured to the micrometre there: the parts are in the same place
  });
  it("touching parts miss exactly what is required; a recorded 0 does not say whether they touch or overlap", () => {
    expect(liveCard(measured({ distance_mm: 0, common_volume_mm3: 0, overlap: false }), 0.3)).toMatchObject({ actual: "touching, or at most 0.0001 mm apart", rest: "0.300 mm" });
    expect(cardOf(deciding(failed({ margin: { value_mm: 0, requirement_mm: 0.3, margin_mm: -0.3, pair: PAIR } })))).toMatchObject({ actual: "touching, overlapping, or at most 0.0001 mm apart", rest: null, short: true });
  });
  it("says \"now\" only while the server answers", () => {
    for (const m of [measured({ distance_mm: 0.2, exact: true }), measured({ distance_mm: 0.2, exact: false }), measured({ distance_mm: 0, common_volume_mm3: 1.8, overlap: true })]) {
      expect(sourceNow(m, false)).toMatch(/before the server stopped answering/);
      expect(sourceNow(m, false)).not.toMatch(/now/);
    }
  });
  it("the first violation has no recorded distance: another event's number is not put in its place", () => {
    const m = lamp([]), f = failed();
    expect(inView(f, places(f, m).first)).toBeNull();
    expect(cardOf(inView(f, places(f, m).smallest))).toMatchObject({ actual: "0.200 mm" });
  });
  it("the requirement is the one of the pair on screen", () => {
    const m = motion();
    m.pairs!.find((p) => p.pair.join() === PLUG.join())!.requirement_mm = 0.7;
    expect([limitAt(m, PLUG, 3), limitAt(m, LID, 3)]).toEqual([0.7, 0.3]);
  });
});

it("says contact only when the parts meet", () => {
  const at = (kind: string) => ({ ...lamp([]), first_failure: { value: 1, pair: PAIR, kind } }) as unknown as Motion;
  expect(firstWord(at("below minimum clearance"))).toBe("First violation");
  expect(firstWord(at("below minimum clearance, reaching contact"))).toBe("First violation"); // it is met before the contact
  expect(firstWord(at("interference"))).toBe("First contact");
});
it("says that no gap is left only where the parts are known to overlap", () => {
  const at = (o: object) => ({ ...lamp([]), worst: { value: 4, pair: PAIR, ...o } }) as unknown as Motion;
  expect(smallWord(at({ distance_mm: 0.2 }))).toBe("Smallest measured gap");
  expect(smallWord(at({ distance_mm: 0, overlap: true }))).toBe("No gap left");
  expect(smallWord(at({ distance_mm: 0, overlap: true, upper_bound: true }))).toBe("No gap left");
  for (const overlap of [false, null, undefined]) expect(smallWord(at({ distance_mm: 0, overlap }))).toBe("Smallest measured gap"); // a 0 alone does not say so (audit of rc3)
  const inside = at({ distance_mm: 0 }); // the checker's own stretch of overlap is a witness, too
  inside.tracks = { ...inside.tracks, certified: [{ lo: 3, hi: 5, kind: "interference", pair: PAIR } as never] };
  expect(smallWord(inside)).toBe("No gap left");
  expect(smallWord(at({}))).toBe("Smallest measured gap"); // nothing recorded: nothing claimed
});

/** The cartridge as the checker and the server really write it (revision A, run on Dec 24): connector 0.100 mm, shield can 0.600 mm at the same face. */
describe("a check with two violated pairs", () => {
  const CON = ["@1:connector", "@1:latch_boss"], CAN = ["@1:shield_can", "@1:latch_boss"];
  const base = motion({ first: { pair: CON, profile: [[0, 0.8], [1.78, 0.295], [8.2, 0.295], [20, 9]], at: 1.783752 }, limiting: { pair: CAN, profile: [[0, 9], [10, 0], [18, 0], [20, 3]], at: 10.00061, mm: 0 }, others: [] });
  const m = { ...base, tracks: { ...base.tracks, certified: [iv("unproved", 1.5625, 1.782227, CON), iv("violation", 1.783752, 8.215332, CON), iv("violation", 9.706116, 18.293762, CAN), iv("interference", 10.002136, 17.997742, CAN)] } } as unknown as Motion;
  const change = (pair: string[], text: string | null, amount_mm: number | null, from: number, to: number, included_in: string | null = null) => ({ item: pair.join(" | "), pair, text, amount_mm, requirement_mm: 0.3, margin_mm: amount_mm === null ? null : -amount_mm, included_in, stretches: [{ param: "s", unit: "mm", from, to, below_mm: 0.295, about: { from: from - 0.0073, to: to + 0.0073 } }] });
  const f = failed({
    parts: [], margin: { value_mm: 0, requirement_mm: 0.3, margin_mm: -0.6, basis: "suggested_change", pair: CAN },
    reasons: [{ code: "interference", status: "FAIL", message: "interference over stroke 10.0021..17.9977 mm (sampled common volume up to 1.8000 mm^3)", moving: "shield_can", obstacle: "latch_boss", interval: [10.00213623046875, 17.99774169921875] }], // plain names, as the run writes them
    changes: [change(CON, "open that gap by 0.100 mm", 0.1, 1.783752, 8.215332, CAN.join(" | ")), change(CAN, "move that face by at least 0.600 mm", 0.6, 9.706116, 18.293762)],
  });
  it("names both places, the collision first, and each place with its own two parts (critic's second look, A)", () => {
    const said = headline(f, m, name)!;
    expect(said).toBe("shield_can runs into latch_boss at 10.00 mm. The first violation is connector to latch_boss at 1.78 mm.");
    // 1.78 mm is the connector's: the shield can is too close from 9.70 mm. And nothing is too close "from there on": the stretch ends at 8.22 mm
    expect(said).not.toMatch(/too close from about 1\.78| on\b/);
  });
  it("with one pair the heading gives the whole stretch around the worst place, with its end", () => {
    const one = motion({ first: { pair: CAN, profile: [[0, 9], [3.55, 0.49], [4.375, 0.2], [30, 9]], at: 3.5469 }, limiting: { pair: CAN, profile: [[0, 9], [4.375, 0.2], [30, 9]], at: 4.375, mm: 0.2 }, others: [] });
    const way = (certified: unknown[]) => ({ ...one, tracks: { ...one.tracks, certified } }) as unknown as Motion;
    const g = failed({ parts: [], margin: { value_mm: 0.2, requirement_mm: 0.3, margin_mm: -0.1, pair: CAN }, changes: [change(CAN, "open that gap", 0.1, 3.5469, 20.4531)] }, 4.375);
    expect(headline(g, way([iv("violation", 3.5469, 20.4531, CAN)]), name)).toBe("shield_can comes within 0.200 mm of latch_boss at 4.38 mm; too close from about 3.54 to 20.46 mm");
    // the first violation lies in another stretch of the same pair: it is named, and not joined to this stretch
    const two = headline(g, way([iv("violation", 3.5469, 3.9, CAN), iv("violation", 4.2, 4.6, CAN)]), name);
    expect(two).toBe("shield_can comes within 0.200 mm of latch_boss at 4.38 mm. The first violation is at 3.55 mm.");
    // no stretch known: only the places
    expect(headline(g, way([]), name)).toBe("shield_can comes within 0.200 mm of latch_boss at 4.38 mm. The first violation is at 3.55 mm.");
  });
  it("the mark in the view gives the gap first, and the position never without its at (critic's third look, 2)", () => {
    const one = motion({ first: { pair: CAN, profile: [[0, 9], [3.55, 0.295], [30, 9]], at: 3.55 }, limiting: { pair: CAN, profile: [[0, 9], [4.375, 0.2], [30, 9]], at: 4.375, mm: 0.2 }, others: [] });
    const f1 = failed({ parts: [], margin: { value_mm: 0.2, requirement_mm: 0.3, margin_mm: -0.1, pair: CAN } }, 4.375);
    const { first, smallest } = places(f1, one);
    const small = markText(f1, one, smallest, 4.375, "Smallest measured gap");
    expect([small.what, small.where]).toEqual(["Smallest measured gap: 0.200 mm", "at 4.38 mm of the way"]);
    const start = markText(f1, one, first, first!.mark.value, "First violation");
    expect(start.what).toMatch(/^First violation(: 0\.\d{3} mm)?$/);
    expect(start.where).toMatch(/^at \d+\.\d\d mm of the way$/);
    // the result records no distance for a first violation: the mark takes what is measured at this position
    const now = { distance_mm: 0.29453, exact: true } as never;
    expect(markText(f1, one, first, first!.mark.value, "First violation", now).what).toBe("First violation: 0.295 mm");
    expect(markText(f1, one, first, first!.mark.value, "First violation", { distance_mm: 0.29453, exact: false } as never).what).toBe("First violation: at most 0.295 mm");
    expect(markText(f1, one, null, 7, "Interpolated pose", now).what).toBe("Interpolated pose");
    // a passed movement whose smallest gap lies at its start: "Smallest measured gap 0.00 mm" read as parts that touch
    const flat = motion({ first: null, limiting: { pair: CAN, profile: [[0, 1], [90, 1]], at: 0, mm: 1 }, others: [] });
    const g = failed({ verdict: "PASS", parts: [], margin: { value_mm: 1, requirement_mm: 0.5, margin_mm: 0.5, pair: CAN } }, 0);
    expect(markText(g, flat, places(g, flat).smallest, 0, "Smallest measured gap")).toMatchObject({ what: "Smallest measured gap: 1.000 mm", where: "at 0.00 mm of the way" });
    // no gap left, and a position without a recorded event: no number that could be taken for a gap
    const none = motion({ first: null, limiting: { pair: CAN, profile: [[0, 9], [10, 0], [30, 9]], at: 10, mm: 0 }, others: [] });
    const gone = failed({ parts: [], margin: { value_mm: 0, requirement_mm: 0.3, margin_mm: -0.3, overlap: true, pair: CAN } }, 10);
    expect(markText(gone, none, places(gone, none).smallest, 10, "No gap left").what).toBe("No gap left");
    expect(markText(f1, one, null, 7, "Interpolated pose")).toMatchObject({ what: "Interpolated pose", where: "at 7.00 mm of the way" });
  });
  it("below a smallest measured gap stands what lies between the measured positions (critic's second look, C)", () => {
    expect(betweenText(0.643748, false)).toBe("Between the measured positions at least 0.643 mm is certain.");
    expect(betweenText(0.0004, false)).toBe("Between the measured positions the gap can be smaller.");
    expect(betweenText(null, true)).toBe("Between the measured positions the gap can be smaller. How small it can be is said only for a current result.");
  });
  it("has the suggestion of every pair; the one on the screen first, otherwise the worst", () => {
    expect(helps(f, m, name).map((h) => h.pair)).toEqual([CAN, CON]);
    expect(helps(f, m, name, CON).map((h) => h.pair)).toEqual([CON, CAN]);
    expect(helps(f, m, name).every((h) => h.text)).toBe(true);
  });
  it("with a suggestion for one pair only, the other one is named with what still happens to it", () => {
    const old = { ...f, changes: undefined, change: { text: "open that gap by 0.100 mm", item: CON.join(" | ") } } as never;
    const [first, second] = helps(old, m, name);
    expect([first.pair, first.text]).toEqual([CAN, null]);
    expect(first.still).toMatch(/^shield_can runs into latch_boss from 10\.00 to 18\.00 mm/);
    expect(second.text).toContain("0.100 mm");
    const unsaid = { ...f, changes: [f.changes![0], { ...f.changes![1], text: null }] };
    expect(helps(unsaid as never, m, name).filter((h) => !h.text && !h.included).map((h) => h.pair)).toEqual([CAN]);
  });
  it("says of the overlap what the run recorded, as sampled and for the whole stretch", () => {
    expect(overlapFacts(f, m, CAN)).toEqual({ volume: "common volume up to 1.8 mm³ from 10.00 to 18.00 mm, sampled", clear: "0.600 mm is missing: 0.300 mm into the path and 0.300 mm required" });
    expect(overlapFacts(f, m, CON)).toEqual({ volume: null, clear: null });
    // two parts of one name: the reasons cannot be told apart, so none is taken
    expect(overlapFacts({ ...f, reasons: [f.reasons[0], { ...f.reasons[0] }] }, m, CAN).volume).toBeNull();
    // the amount for a PASS is the server's own (the checker was run for it: 0.600 and 0.605 give none); what is missing keeps its own number, and the depth is not made larger by either
    const pass = { ...f.changes![1], amount_mm: 0.63, margin_mm: -0.6, contains: { overlap_mm: 0.3, missing_mm: null, required_mm: 0.3, band_mm: 0.005, proof_mm: 0.025 } };
    const clear = (c: object) => overlapFacts({ ...f, changes: [f.changes![0], { ...pass, ...c }] } as never, m, CAN).clear;
    expect(clear({})).toBe("0.600 mm is missing: 0.300 mm into the path and 0.300 mm required. A PASS needs a change of at least 0.630 mm"); // "needs 0.630 mm" below "Required 0.300 mm" read as a gap; and another face can be as close: never "is enough"
    for (const c of [{ contains: null }, { contains: undefined }, { amount_mm: null }, { amount_mm: 0.64 }]) expect(clear(c)).toBe("0.600 mm is missing: 0.300 mm into the path and 0.300 mm required");
    // a margin that is just the requirement does not say how deep: no depth is worked out
    expect(overlapFacts({ ...f, changes: [{ ...f.changes![1], amount_mm: null, margin_mm: -0.3 }] } as never, m, CAN).clear).toBeNull();
  });
  it("says where the distance crosses the requirement, and what was found, each by its own name", () => {
    const [con] = stretches(m, f);
    expect(stretchText(m, con, name)).toBe("connector is closer than 0.300 mm to latch_boss from about 1.78 to 8.22 mm");
    expect(foundText(m, con)).toBe("found below 0.295 mm (the checker's band of 0.005 mm) from 1.78 to 8.22 mm");
    expect(foundText(m, stretches(m)[0])).toBeNull(); // the server did not say it: nothing is worked out here
  });
  it("no sentence promises a PASS or calls a stretch proven", () => {
    const all = [headline(f, m, name), sentence(f, m, name), ...helps(f, m, name).flatMap((h) => [h.text, h.still]), ...stretches(m, f).flatMap((s) => [stretchText(m, s, name), foundText(m, s)])].join(" ");
    expect(all).not.toMatch(/PASS|proven (closer|from|too)/);
  });
});
it("says whether tolerances were part of it", () => {
  const d = (tolerance: string | null) => ({ verdict: { overall: "PASS", tolerance } }) as never;
  expect(coverText(failed({ verdict: "PASS", aspect: "nominal" }), d(null))).toBe("Checked as drawn, without tolerances.");
  expect(coverText(failed({ verdict: "PASS", aspect: "tolerance" }), d("PASS"))).toBe("Checked with the stated tolerances.");
  expect(coverText(failed({ verdict: "PASS", aspect: "nominal" }), d("PASS"))).toMatch(/tolerances are a check of their own/);
  expect(coverText(failed({ verdict: "ERROR" }), d(null))).toBeNull();
});
