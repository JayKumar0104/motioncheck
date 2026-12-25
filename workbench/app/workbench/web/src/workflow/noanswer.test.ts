/** Found by the walk `cards` on the frozen rc4: beside INCONCLUSIVE the card said "To spare 0.200 mm". The 0.200 was measured, and the check has no answer. "To spare" and "Missing" are answers: they stand
 * beside a PASS, or beside the FAIL of that very row. Beside every other word the number is told as what it is: measured, and no answer. */
import { describe, expect, it } from "vitest";
import type { Finding, Motion, Statement } from "../contract";
import { homeEvent, marginText } from "../store/logic";
import { answers, cardOf, deciding, liveCard, NO_ANSWER, sideText } from "./statement";
import { markText, places, sentence } from "./story";

const name = (k: string) => k.replace(/^@1:/, ""), AB = ["@1:door", "@1:frame"];
const row = (status: string, o: Partial<Statement> = {}): Statement => ({ row: "r", role: "deciding", status, quantity: "gap", says: "gap", between: AB, of: null, value: 0.4, unit: "mm", at_most: false, overlap: false, overlap_mm: null, limit: 0.2, sense: "min", difference: 0.2, side: "spare",
  at: { param: "s", value: 0, unit: "mm" }, point_mm: [1, 2, 3], points_mm: null, scenario: null, ...o });
const F = (verdict: string, s: Statement[] = [row("PASS")]) => ({ id: "f", requirement_id: "f", kind: "swing", aspect: "operation", verdict, headline: "", parts: AB, faces: [], reasons: [{ code: "not_proven", status: "INCONCLUSIVE", message: "it is not proven" }], statements: s,
  margin: { value_mm: 0.4, requirement_mm: 0.2, margin_mm: 0.2, kind: "at_least", pair: AB } }) as unknown as Finding;
const way = { id: "m", finding_id: "f", kind: "rotation", moving: [AB[0]], param: { name: "s", unit: "mm", min: 0, max: 10, convention: "" }, witness_poses: [], tracks: { sampled: [], certified: [] }, limiting: { value: 0, pair: AB, distance_mm: 0.4 }, worst: { value: 0, pair: AB, distance_mm: 0.4 } } as unknown as Motion;
const ANSWER = /spare|missing|too much|[+−]\d/i;

describe("a verdict that is no answer", () => {
  it.each(["INCONCLUSIVE", "UNDECIDED", "ERROR", "NOT_RUN", "NOT RUN", "not run", "", "SOMETHING_NEW"])("%s: the measured number stays, and nothing is concluded from it", (verdict) => {
    for (const s of [[row("PASS")], [row("FAIL", { value: 0.1, difference: 0.1, side: "missing" })], [row("INCONCLUSIVE")]]) {
      const f = F(verdict, s);
      expect(answers(f)).toBe(false);
      const c = cardOf(deciding(f), answers(f))!;
      expect([c.actual, c.required, c.rest, c.restName, c.short]).toEqual([s[0].value === 0.4 ? "0.400 mm" : "0.100 mm", "0.200 mm", null, null, null]);
      expect(marginText(f)).toBe(`${c.actual}, no answer`);
      expect(homeEvent(f, way)?.kind).toBe("limiting");
      const bar = markText(f, way, places(f, way).smallest, 0, "Smallest measured gap").what;
      expect(bar).toBe(`Smallest measured gap: ${c.actual}, no answer`);
      expect([JSON.stringify(c), marginText(f), bar, sentence(f, way, name), sideText(s[0], verdict)].join(" ")).not.toMatch(ANSWER);
      expect(sideText(s[0], verdict)).toBe(`${c.actual} measured, no answer`);
    }
    expect(liveCard({ distance_mm: 0.1, exact: true, overlap: false } as never, 0.2, false)).toMatchObject({ actual: "0.100 mm", required: "0.200 mm", rest: null, restName: null, short: null });
  });
  it("without a row there is no number, whatever the margin block says", () => {
    expect([marginText(F("INCONCLUSIVE", [])), cardOf(deciding(F("INCONCLUSIVE", [])), false)]).toEqual([null, null]);
  });
  it("is said in one sentence, the same as in the report", () => expect(NO_ANSWER).toBe("This was measured; it is no answer."));
  it("PASS and the FAIL of this very row are answers, also as recorded, in a trial or in an older file: there the verdict itself is marked, and the row still is its own", () => {
    expect(cardOf(deciding(F("PASS")), true)).toMatchObject({ rest: "0.200 mm", restName: "To spare" });
    const bad = F("FAIL", [row("FAIL", { value: 0.1, difference: 0.1, side: "missing" })]);
    expect(cardOf(deciding(bad), answers(bad))).toMatchObject({ rest: "0.100 mm", restName: "Missing" });
    expect([answers(F("PASS")), answers(bad), marginText(F("PASS")), marginText(bad)]).toEqual([true, true, "+0.200 mm", "−0.100 mm"]);
    expect(deciding(F("FAIL"))).toBeNull(); // a FAIL with only a passing row has none
  });
});
