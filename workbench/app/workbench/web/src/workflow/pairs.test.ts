import { expect, it } from "vitest";
import type { ComparisonRow } from "../contract";
import { limitingItems, measuredOnly, pairLines, partChange, type PairEntry } from "./pairs";

const CAP = ["@1:cap", "@1:bar"], TRAY = ["@1:tray", "@1:housing"];
const e = (o: Partial<PairEntry>): PairEntry => ({ item: "x", pair: CAP, requirement_mm: 0.5, before: null, after: null, ...o });
it("gives a difference within one pair only; the smallest gap after is a line of its own", () => {
  const l = pairLines([
    e({ item: "tray", pair: TRAY, before: { value_mm: 1, margin_mm: 0.5, status: "PASS" }, after: { value_mm: 1, margin_mm: 0.5, status: "PASS" }, roles: ["limiting_after"] }),
    e({ item: "cap", before: { value_mm: 0.3, margin_mm: -0.2, status: "FAIL" }, after: { value_mm: 1.1, margin_mm: 0.6, status: "PASS" }, roles: ["failed_before", "limiting_before"] }),
  ]);
  expect(l.map((x) => [x.key, x.before, x.after, x.change, x.role])).toEqual([
    ["cap", "0.300 mm", "1.100 mm", "+0.800 mm", "Failed before. Smallest gap before the change."],
    ["tray", "1.000 mm", "1.000 mm", expect.stringMatching(/0\.000 mm/), "Smallest gap after the change."],
  ]);
});
it("on a way the smallest gap is the smallest measured one, and it is known that something lies between", () => {
  const at = { at_before: { at_stroke_mm: 4.375 }, at_after: { at_stroke_mm: 4.0625 } };
  const say = (roles: string[], o = {}) => pairLines([e({ ...at, ...o, roles })])[0].role;
  expect(say(["failed_before", "limiting_before", "limiting_after"])).toBe("Failed before. Smallest measured gap before and after.");
  expect([measuredOnly([e(at)]), measuredOnly([e({ at_before: null })]), measuredOnly(undefined)]).toEqual([true, false, false]);
  expect(say(["fails_now", "failed_before"])).toBe("Fails before and after.");
  expect(say(["limiting_after"], { at_before: null, at_after: null })).toBe("Smallest gap after the change."); // at rest nothing lies between
});
it("an overlap is no gap, and what was not measured is not worked out", () => {
  const [a] = pairLines([e({ before: { value_mm: 0, margin_mm: -0.8, status: "FAIL", overlap: true }, after: { value_mm: 1.1, margin_mm: 0.6 }, roles: ["failed_before"] })]);
  expect([a.before, a.after, a.change]).toEqual(["overlap", "1.100 mm", null]);
  const [b] = pairLines([e({ before: { value_mm: 0.3, margin_mm: -0.2 }, after: null })]);
  expect([b.before, b.after, b.change]).toEqual(["0.300 mm", "not measured", null]);
  // 0 and no witness of an overlap: nothing is concluded from it
  const [t] = pairLines([e({ before: { value_mm: 0, margin_mm: -0.5 }, after: { value_mm: 0.5, margin_mm: 0 } })]);
  expect([t.before, t.change]).toEqual(["touching, overlapping, or at most 0.0001 mm apart", null]);
});
it("knows when the two smallest gaps are of different pairs", () => {
  const r = (a: string | null, b: string | null) => ({ margin: { nominal: { item_before: a, item_after: b } } }) as unknown as ComparisonRow;
  expect(limitingItems(r("@1:cap | @1:bar", "@1:tray | @1:housing")).same).toBe(false);
  expect(limitingItems(r("@1:cap | @1:bar", "@1:bar | @1:cap")).same).toBe(true);
  expect(limitingItems(r(null, "@1:tray | @1:housing")).same).toBe(true); // not known: nothing is claimed about it here
});
it("a part that only became shorter is not called moved", () => {
  expect(partChange({ change: "changed", same_shape: false, same_place: false })).toBe("other shape");
  expect(partChange({ change: "moved", same_shape: true, same_place: false })).toBe("moved: same volume and size at another place; whether a feature changed isn't known");
  expect(partChange({ change: "changed", same_shape: false, what: "0.800 mm less in Z; the lower Z side of its box has not moved" })).toMatch(/0\.800 mm less in Z/);
});
