/** The preview before a run: what it may say. The lamp's numbers are derived in lanes/mcux/e2e/EXPECTED.md. */
import { describe, expect, it } from "vitest";
import type { ProbeSample } from "../contract";
import type { AuthoringDoc, Spec } from "./types";
import { closest, leftOut, noPreview, NO_GAP, positions, previewText, provenAll, type GapPreview } from "./sample";

const name = (k: string) => k.replace(/^@1:/, "");
const real = (s: number) => (s < 4 ? Math.hypot(0.2, 4 - s) : s <= 20 ? 0.2 : Math.hypot(0.2, s - 20));
const lamp = positions(0, 40).map((v) => ({ value: v, distance_mm: real(v), pair: ["@1:battery_pack", "@1:retaining_rib"], point_a_mm: [0, 10, 0], point_b_mm: [0, 10.2, 0] }) as ProbeSample);
const got = (o: Partial<GapPreview> = {}): GapPreview => ({ key: "k", status: "done", points: lamp, proven: true, ...o });

it("looks at 25 positions, both ends included, and at one when nothing moves", () => {
  expect(positions(0, 40)).toHaveLength(25);
  expect([positions(-27, 0)[0], positions(-27, 0).at(-1)]).toEqual([-27, 0]);
  expect(positions(0, 0)).toEqual([0]);
});
describe("the words", () => {
  it("are those of the contract, and never a verdict", () => {
    const t = previewText(got(), 25, 0.5, " mm", name);
    expect(t.title).toBe("Preview: exact at 25 positions, nothing said between them. No verdict.");
    expect(t.closest).toMatch(/^battery_pack to retaining_rib: 0\.200 mm at \d+\.\d\d mm, you ask for 0\.500 mm$/);
    expect(t.under).toBe(true);
    expect(JSON.stringify(t)).not.toMatch(/pass|fail|safe|clear/i);
  });
  it("say exact only when all of it is proven", () => {
    expect(previewText(got({ proven: false }), 25, 0.5, " mm", name).title).toMatch(/not proven/);
    expect(previewText(got({ proven: false }), 25, 0.5, " mm", name).title).not.toMatch(/\bexact\b/);
    expect(provenAll({ samples: lamp, note: "exact distances at sampled poses" })).toBe(true);
    expect(provenAll({ samples: lamp, note: "at some of them the closest place of curved parts was searched and not proven" })).toBe(false);
    expect(provenAll({ samples: lamp.map((s, i) => ({ ...s, exact: i !== 3 })) as ProbeSample[], note: "" })).toBe(false); // one is enough
  });
  it("count the positions that came back, not those that were asked for", () => {
    expect(previewText(got({ points: lamp.slice(0, 9) }), 25, 0.5, " mm", name).title).toContain("at 9 positions of 25");
  });
  it("at rest there is nothing in between", () => {
    expect(previewText(got({ points: [lamp[0]] }), 1, null, " mm", name).title).toBe("Preview: exact as drawn. No verdict.");
  });
  it("without points there is no number", () => expect(previewText({ ...NO_GAP, status: "done" }, 25, 0.5, " mm", name).closest).toBeNull());
});
it("the closest of the positions", () => expect(closest(lamp)!.distance_mm).toBeCloseTo(0.2, 12));
describe("what is not previewed says why", () => {
  const doc = { states: [{ id: "open", from: "closed" }, { id: "closed", pose: [{}] }] } as unknown as AuthoringDoc;
  const spec = (o: object) => ({ form: "move", state: null, parts: {}, values: {}, faces: {}, ...o }) as unknown as Spec;
  it("a tool, holes, and a step whose parts stand elsewhere", () => {
    const roles = { moving: ["a"] };
    expect(noPreview(spec({ form: "tool_approach" }), doc, roles, true)).toMatch(/not a part/);
    expect(noPreview(spec({ form: "pcb_mounting" }), doc, roles, false)).toMatch(/matched by the checker/);
    expect(noPreview(spec({ state: "open" }), doc, roles, true)).toMatch(/closed/); // inherited from the step before
    expect(noPreview(spec({}), doc, roles, true)).toBeNull();
    expect(noPreview(spec({}), doc, {}, true)).toMatch(/Choose/);
  });
  it("declared contact is left out of the measuring", () => {
    expect(leftOut("swing", { base: ["pin"], obstacles: ["wall"] })).toEqual(["pin"]);
    expect(leftOut("clearance", { base: ["pin"] })).toEqual([]);
  });
});
