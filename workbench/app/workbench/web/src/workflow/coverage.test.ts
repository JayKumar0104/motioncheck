/** cover.toml of the package review of rc4 (W1): a lid is lifted from its base; a beam lies across the way and collides from 3 mm on. `only_lip` has obstacles = ["lip"], `but_beam` has exclude = ["beam"]: both
 * pass, and both say nothing about the beam. */
import { expect, it } from "vitest";
import type { Finding } from "../contract";
import { aboutCheck } from "../ui/lib/checks";
import { plainComparison } from "./compared";
import { coverageCompared, coverageOf, coverageText, leftOutIn, listed } from "./coverage";

const name = (k: string) => k.replace(/^@1:/, "");
const LIP = { against: ["@1:lbase", "@1:lip"], left_out: [{ solid: "@1:beam", why: "not_named" }] }, BUT = { against: ["@1:lbase", "@1:lip"], left_out: [{ solid: "@1:beam", why: "excluded" }] }, ALL = { against: ["@1:lbase", "@1:lip", "@1:beam"], left_out: [] };
const f = (id: string, coverage: unknown) => ({ id, coverage }) as unknown as Finding;

it("names what was looked at, and what was not", () => {
  for (const c of [LIP, BUT, { ...BUT, left_out: [{ solid: "@1:beam", why: "a_new_word" }] }]) expect(coverageText(c, name)).toEqual({ against: "Against lbase and lip.", left: "Not checked: beam, left out in the check." });
  expect(coverageText(ALL, name)).toEqual({ against: "Against lbase, lip and beam.", left: null });
  expect(coverageText({ against: ["@1:lip"], left_out: null }, name)).toEqual({ against: "Against lip. Which other parts were there is not recorded.", left: null }); // a gap at rest: its own parts
});
it("counts the solids that the project does not name (an insertion or a plug outside of a procedure)", () => {
  const c = (solids: string[] | null, others?: number) => coverageText({ against: ["@1:wall"], left_out: solids && solids.map((solid) => ({ solid, why: "not_named" })), others }, name).left;
  expect(c(["@1:tray", "@1:beam"], 1)).toBe("Not checked: tray, beam and 1 solid that the project does not name, left out in the check.");
  for (const s of [[], null]) expect(c(s, 3)).toBe("Not checked: 3 solids that the project does not name, left out in the check.");
  expect([c(["@1:tray"], 0), c([], -1), c([], 1.5)]).toEqual(["Not checked: tray, left out in the check.", null, null]);
  expect(leftOutIn([f("plug", { against: [], left_out: [{ solid: "@1:tray", why: "" }], others: 2 })], (x) => x.id, name)).toBe("Not checked: tray in plug; 2 solids that the project does not name in plug.");
  expect(coverageCompared({ ...ALL, others: 1 }, ALL, name)).toMatch(/did not look at the same parts/);
});
it("claims nothing when the record does not say it, and never takes the list of parts for it", () => {
  for (const c of [undefined, null, {}, { against: null, left_out: null }, { against: "x" }]) expect(coverageText(c, name)).toEqual({ against: "Which parts this check looked at is not recorded.", left: null });
  expect(coverageOf({ against: ["a", 5], left_out: [{ solid: "b" }, null, { why: "x" }] })).toEqual({ against: ["a"], left_out: [{ solid: "b", why: "" }] });
});
it("the note of a result that passed names each left-out part with its checks", () => {
  expect(leftOutIn([f("only_lip", LIP), f("but_beam", BUT)], (x) => x.id, name)).toBe("Not checked: beam in only_lip and but_beam.");
  expect(leftOutIn([f("a", BUT), f("b", { ...BUT, left_out: [{ solid: "@1:cap", why: "excluded" }] })], (x) => x.id, name)).toBe("Not checked: beam in a; cap in b.");
  expect(leftOutIn([f("a", ALL)], (x) => x.id, name)).toBeNull();
  for (const c of [undefined, null, { against: null, left_out: null }]) expect(leftOutIn([f("a", ALL), f("b", c)], (x) => x.id, name)).toBe("Which parts were looked at is not recorded for b.");
});
it("two results that did not look at the same parts say so", () => {
  expect(coverageCompared(ALL, BUT, name)).toBe("The two results did not look at the same parts. Before: Against lbase, lip and beam. After: Against lbase and lip. Not checked: beam, left out in the check.");
  expect(coverageCompared(LIP, BUT, name)).toBe("Not checked on either side: beam, left out in the check.");
  expect([coverageCompared(ALL, ALL, name), coverageCompared(null, undefined, name)]).toEqual([null, null]);
  expect(coverageCompared(null, ALL, name)).toMatch(/Before: Which parts this check looked at is not recorded\. After: Against/);
  const row = plainComparison({ before: {}, after: {}, parts: [], rows: [{ id: "x", kind: "lift_off", presence: "both", parts: [], coverage: { before: ALL, after: BUT, note: "a confirmed repair" } }] } as never).rows[0];
  expect(row.coverage).toEqual({ before: ALL, after: BUT });
});
it("a list of checks says what a check leaves out, by its own words", () => {
  const check = (parts: object) => aboutCheck({ form: "lift_off", summary: "lid off lbase, 6 mm", spec: { parts, values: {} } } as never);
  expect([check({ obstacles: "*" }), check({ obstacles: [{ alias: "lip" }] }), check({ obstacles: "*", exclude: [{ alias: "beam" }] })]).toEqual(["lid off lbase, 6 mm", "lid off lbase, 6 mm, only against lip", "lid off lbase, 6 mm, not against beam"]);
});
it("a long list is cut with its number, and the whole of it is still there", () => {
  expect(listed(["a", "b", "c", "d"], 2)).toBe("a, b and 2 more");
  const many = Array.from({ length: 16 }, (_, i) => `@1:p${i}`), t = coverageText({ against: ["@1:lip"], left_out: many.map((solid) => ({ solid, why: "not_named" })) }, name);
  expect(t.left).toBe("Not checked: p0, p1, p2, p3, p4, p5, p6, p7 and 8 more, left out in the check.");
  expect([t.all?.left.length, t.all?.left[15], t.all?.against]).toEqual([16, "p15", ["lip"]]);
  expect(coverageText(BUT, name).all).toBeUndefined();
});
