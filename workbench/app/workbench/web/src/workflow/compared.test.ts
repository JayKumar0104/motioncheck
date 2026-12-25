/** Audit of rc2, W1: a comparison file affirmed "a confirmed binding ... and the required proof", between any two results. The page says nothing of the kind,
 * whatever it is sent. The words below are those of real files. */
import { describe, expect, it } from "vitest";
import type { ComparisonView } from "../contract";
import { common, plainComparison, rowMeaning, rowOpen, sameCheckIn } from "./compared";
import { AFFIRMED, old, PAIR, WHY } from "../test/oldComparison";
import { asRecordedDoc, asRecordedText, LEFT_OUT } from "./product";

const seen = (o: object = {}, r: object = {}): ComparisonView => plainComparison(old(o, r));

describe("a comparison on its way into the page", () => {
  it("keeps verdicts, numbers and names, and loses every sentence about a binding, a proof or a repair", () => {
    const doc = asRecordedDoc({ source: { path: "/w/x.json", sha256: "x" }, findings: [], comparison: old(), warnings: [WHY, "comparison before part bindings: gone"], unsupported: [{ code: "c", message: `row fit: ${WHY}.` }] } as Record<string, unknown>);
    expect(JSON.stringify(doc)).not.toMatch(AFFIRMED);
    const c = doc.comparison as ComparisonView, r = c.rows[0];
    expect([c.before.verdict, c.after.verdict, r.overall, r.margin_delta_mm, c.unread]).toEqual(["FAIL", "PASS", { before: "FAIL", after: "PASS" }, 1, ["after"]]);
    expect((r.pairs as object[])[0]).toMatchObject({ item: PAIR.item, requirement_mm: 0.2, before: { value_mm: 0, margin_mm: -0.8, status: "FAIL" }, after: { value_mm: 0.4 }, roles: ["failed_before", "limiting_after"] });
    expect(c.parts[0]).toMatchObject({ alias: "clip", what: "0.800 mm less in Z" });
    expect(r.where).toMatchObject({ xyz_mm: [0, 1, 2], side: "before" });
    expect(plainComparison(c)).toEqual({ ...c, unread: [] }); // once more changes nothing about what is shown
  });
  it("odd contents make no page and no claim", () => {
    for (const x of [null, 1, "verified", [], {}, { rows: "x", parts: 3, before: [] }, { rows: [null, 7, { id: 3, overall: "PASS", pairs: [null] }] }]) {
      const c = plainComparison(x);
      expect(common(c).comparable).toBe(false);
      for (const r of c.rows) expect(rowMeaning(c, r)).not.toMatch(/pass, as recorded/i);
    }
  });
  it("the log of a job and other prose lose those sentences, not the lines beside them", () => {
    const log = `overall FAIL -> PASS\nfit/lower: ${WHY}\nnothing else changed; no verified fix\n1 recorded fix(es)`;
    expect(asRecordedText(log)).not.toMatch(/confirmed binding|required proof|nominal_proved|recorded fix/);
    expect(asRecordedText(log).split("\n")).toMatchObject(["overall FAIL -> PASS", LEFT_OUT, "nothing else changed; no verified fix", expect.any(String)]);
    expect(asRecordedText(asRecordedText(log))).toBe(asRecordedText(log));
    for (const denied of ["no confirmed binding", "it is not credited", "the clearance is proven over the whole way"]) expect(asRecordedText(denied)).toBe(denied);
  });
});

describe("what two verdicts mean", () => {
  const means = (o: object = {}, r: object = {}) => { const c = seen(o, r); return rowMeaning(c, c.rows[0]); };
  const overall = (before: string | null, after: string | null) => ({ overall: { before, after }, nominal: { before, after } });
  it("is said by the page, from the verdicts", () => {
    expect(means()).toBe("Fail to pass, as recorded.");
    expect(means({}, overall("PASS", "FAIL"))).toBe("Passed before and fails after the change.");
    expect(means({}, overall("FAIL", "FAIL"))).toBe("Same verdict before and after.");
    expect(means({}, overall("INCONCLUSIVE", "PASS"))).toMatch(/before, .*after, as recorded\./);
    expect(means({}, overall(null, "PASS"))).toBe("One side has no verdict.");
    expect(means({}, { presence: "added" })).toBe("Only the later result has this check.");
    expect(means({}, { presence: "removed" })).toBe("Only the earlier result has this check.");
    const same = [{ slot: 1, file: "/w/a.step", sha256: "a" }];
    expect(means({ after: { project: "bay", inputs: same, verdict: "PASS" } })).toMatch(/same contents/);
  });
  it("says what the comparison itself leaves open, by its codes and in the page's words", () => {
    const transition = { status: "fail_to_pass", counted: true, text: WHY, not_established: [{ code: "identity", text: WHY }, { code: "proof", text: WHY }, { code: "cause", text: WHY }, { code: "__proto__", text: WHY }, { code: WHY }] };
    const open = (o: object, r: object) => { const c = seen(o, r); return rowOpen(c, c.rows[0]); }, NAMES = "Not established: that parts of the same name are the same parts.";
    expect([means({}, { transition }), open({}, { transition })]).toEqual(["Fail to pass, as recorded.", NAMES]);
    expect([means({}, { transition: { ...transition, counted: false } }), open({}, { transition: { ...transition, counted: false } })]).toEqual(["FAIL before, PASS after, as recorded: it does not count as resolved.", NAMES]);
    expect([means({}, { transition, ...overall("PASS", "FAIL") }), open({}, { transition, ...overall("PASS", "FAIL") })]).toEqual(["Passed before and fails after the change.", null]);
    expect(open({ same_project: false }, { transition })).toBeNull(); // there the first line has said that nothing follows
    expect(open({}, {})).toBeNull();
    const c = seen({}, { transition });
    expect(plainComparison(c)).toEqual({ ...c, unread: [] });
  });
  it("between two projects nothing counts as resolved, and that is said first", () => {
    const names = { before: { project: "bay", verdict: "FAIL", inputs: [] }, after: { project: "cartridge", verdict: "PASS", inputs: [] } };
    for (const o of [{ same_project: false }, names, { ...names, same_project: true }, { same_project: null }, { same_project: undefined }, { same_project: "true" }]) {
      const c = seen(o);
      expect(common(c)).toMatchObject({ comparable: false, first: expect.stringMatching(/Nothing here counts as resolved/) });
      expect(sameCheckIn(c, c.rows[0])).toBe(false);
      expect(rowMeaning(c, c.rows[0])).not.toMatch(/pass, as recorded|resolved/i);
    }
    expect(common(seen(names)).first).toContain("two different projects, bay and cartridge");
    expect([seen(names).parts, seen({ same_project: false }).parts]).toEqual([[], []]); // another design is no change of a part
    expect(seen({ same_project: null }).parts.length).toBe(1);
  });
  it("nor for a requirement that is another one, or not known to be the same", () => {
    for (const definition_changed of [true, null, undefined, "no"]) {
      const c = seen({}, { definition_changed });
      expect(common(c)).toMatchObject({ comparable: false, first: expect.stringMatching(/requirement/) });
      expect(sameCheckIn(c, c.rows[0])).toBe(false);
      expect(rowMeaning(c, c.rows[0])).not.toMatch(/pass, as recorded/i);
    }
    // one of two: the other one still counts, and the first line names the one that does not
    const two = plainComparison({ ...old(), rows: [old().rows[0], { ...old().rows[0], id: "fit/raise", definition_changed: true }] });
    expect(common(two)).toMatchObject({ comparable: true, first: expect.stringMatching(/^raise: not the same requirement on both sides\. What passes there now does not count as resolved/) });
    expect(two.rows.map((r) => sameCheckIn(two, r))).toEqual([true, false]);
    expect(common(seen()).first).toBeNull();
  });
});
