/** Found in the first pictures: a revision that moved the part "every other part" stands for read "None of the 1 parts in these checks changed". */
import { expect, it } from "vitest";
import { comparedText } from "./CompareDock";

const NOT_COMPARED = /Other parts are not compared: they can have changed\./;
it("says which named parts stayed the same, and that the others were not looked at", () => {
  expect(comparedText([{ alias: "battery_pack", change: "unchanged", same_geometry: true }])).toBe("battery_pack did not change: the same file. Other parts are not compared: they can have changed.");
  expect(comparedText([1, 2, 3, 4].map((i) => ({ alias: "p" + i, change: "unchanged", same_geometry: true })))).toMatch(/^4 parts that the checks name did not change: the same file\./);
  for (const parts of [[], [{ alias: "a", change: "moved" }], [{ alias: "a", change: "unchanged" }], [{ alias: "a", change: null }]]) expect(comparedText(parts)).toMatch(NOT_COMPARED);
});
it("equal volume, size and centre are not called no change: the reviewer's case with two mounts that moved against each other", () => {
  for (const same_geometry of [null, undefined, false]) {
    const t = comparedText([{ alias: "pcb", change: "unchanged", same_geometry: true }, { alias: "case", change: "unchanged", same_geometry }], 0);
    expect(t).toBe("pcb did not change: the same file. case: same volume, size and centre; whether a feature moved isn't known.");
    expect(comparedText([{ alias: "case", change: "unchanged", same_geometry }])).not.toMatch(/did not change/);
  }
});
it("a part whose state is not known is not called unchanged", () => {
  expect(comparedText([{ alias: "a", change: null }, { alias: "b" }])).not.toMatch(/did not change/);
});
