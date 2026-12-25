import { expect, it } from "vitest";
import type { OwnCheck } from "../../workflow/api";
import { tickedAtFirst, type Known } from "./against";

const own = (o: Partial<OwnCheck> = {}): OwnCheck => ({ id: "connector_to_lid", kind: "clearance", at_rest: true, asks_mm: 0.5, suggests_mm: 0.3, measured_mm: 0.2, missing_mm: 0.3, weaker: true, preselect: false, say: "Your check connector_to_lid asks for 0.500 mm: 0.300 mm are missing.", say_form: "weaker than your check connector_to_lid, 0.500 mm", ...o });
const known = (proposals: Known["proposals"], state: Known["state"] = "known"): Known => ({ state, proposals, findings: {} });
it("a suggestion that is weaker than the project's own check is never ticked for the user", () => {
  expect(tickedAtFirst(["P-1"], known({ "P-1": [own()] }))).toEqual([]);
  expect(tickedAtFirst(["P-1"], known({ "P-1": [own({ weaker: false, preselect: true }), own()] }))).toEqual([]); // one of two is enough
  expect(tickedAtFirst(["P-1"], known({ "P-2": [own()] }))).toEqual(["P-1"]);
  expect(tickedAtFirst(["P-1", "P-3"], known({}))).toEqual(["P-1"]);
});
it("as long as it is not known whether there is such a check, nothing is ticked", () => {
  expect(tickedAtFirst(["P-1"], known({}, "asked"))).toEqual([]);
  expect(tickedAtFirst(["P-1"], known({}, "unknown"))).toEqual([]);
});
