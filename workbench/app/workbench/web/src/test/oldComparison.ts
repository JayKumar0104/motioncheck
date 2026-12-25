/** A comparison with the words of real files of earlier versions: none of them may be read anywhere on the page (audit of rc2, W1). Tests only. */
export const WHY = "the same requirement (unchanged semantic definition) on a changed input, with a confirmed binding, every applicable tolerance applied and the required proof (nominal_proved)";
/** What would affirm a binding, a proof or a repair. */
export const AFFIRMED = /confirmed binding|binding (is |was )?confirmed|required proof|_proved|after_proof|tolerance applied|credited|fix\b|fixes\b|repair verified|verified repair|proven by/i;
export const PAIR = { item: "@1:module | @1:clip", label: "module / clip", pair: ["@1:module", "@1:clip"], requirement_mm: 0.2, before: { value_mm: 0, margin_mm: -0.8, status: "FAIL", why: WHY }, after: { value_mm: 0.4, margin_mm: 0.2, status: "PASS" }, at_before: { at_stroke_mm: 1, note: WHY }, roles: ["failed_before", "limiting_after", WHY] };
/** An old comparison as a server or a file may send it. */
export const old = (o: object = {}, r: object = {}) => ({
  before: { file: "revA.json", project: "bay", inputs: [{ slot: 1, file: "/w/a.step", sha256: "a", note: WHY }], verdict: { overall: "FAIL", why: WHY } },
  after: { file: "revB.json", project: "bay", inputs: [{ slot: 1, file: "/w/b.step", sha256: "b" }], verdict: { overall: "PASS" } },
  same_project: true, same_requirements: true, headline: "1 verified fix(es) (fit/lower); overall FAIL -> PASS", lines: ["VERIFIED FIX fit/lower: " + WHY], counts: { verified_fix: 1 },
  rows: [{ id: "fit/lower", kind: "insertion", presence: "both", definition_changed: false, resolution: "verified_fix", resolution_kind: "fix_as_recorded", notes: [WHY], pairs_note: WHY, binding_changes: [{ kind: "confirmed" }],
    overall: { before: "FAIL", after: "PASS", change: "verified_fix", why: WHY }, nominal: { before: "FAIL", after: "PASS", why: WHY }, margin: { nominal: { before: -0.8, after: 0.2, item_before: PAIR.item, item_after: PAIR.item }, note: WHY }, margin_delta_mm: 1,
    parts: ["@1:module", "@1:clip"], where: { xyz_mm: [0, 1, 2], side: "before", plane: WHY }, pairs: [PAIR], fix: { status: "verified_fix", credited: true, why: WHY, after_proof: { required: "nominal", obtained: "nominal_proved", complete: true } }, ...r }],
  parts: [{ alias: "clip", change: "changed", what: "0.800 mm less in Z", notes: ["repair verified: " + WHY], solids_before: ["@1:clip"], solids_after: ["@1:clip"] }],
  verified_fixes: ["fit/lower"], recorded_fixes: ["fit/lower"], unverified_resolutions: [{ why: WHY }], binding_sources: { before: { status: "ok", note: WHY }, after: { status: "missing", note: WHY } }, summary: { verified_fix_rows: ["fit/lower"] }, ...o,
});
