/**
 * phase13/SPEC.md F1 (J4): what kind of non-PASS a finding is, for navigation only. Derived from the checker's verdict
 * string and reason codes; it never changes, adds or hides a verdict.
 *
 *   ERROR (or a setup error)                    -> execution error
 *   FAIL                                        -> demonstrated failure (the checker exhibited a violation)
 *   INCONCLUSIVE with a missing-evidence code   -> missing evidence (identity, face, datum, pose, dependency, input)
 *   INCONCLUSIVE with an unsupported code       -> unsupported condition
 *   other INCONCLUSIVE                          -> incomplete proof (near threshold, search limit, unproved stop, ...)
 */
import type { Finding } from "../contract";

export type FindingCategory =
  | "demonstrated_failure"
  | "incomplete_proof"
  | "unsupported_condition"
  | "missing_evidence"
  | "execution_error"
  | "proved"
  | "not_run";

export const CATEGORY_INFO: Record<FindingCategory, { label: string; short: string; explain: string }> = {
  demonstrated_failure: {
    label: "Demonstrated failure",
    short: "failure",
    explain: "The checker exhibited a violation: a witness pose or point where the requirement does not hold.",
  },
  incomplete_proof: {
    label: "Incomplete proof",
    short: "unproved",
    explain:
      "Neither proved nor refuted: the margin is within the band, a search or budget limit was reached, or a stop could not be certified. More evidence or a clearer design margin is needed.",
  },
  unsupported_condition: {
    label: "Unsupported condition",
    short: "unsupported",
    explain: "The checker does not support this geometry or declaration, so it states no verdict either way.",
  },
  missing_evidence: {
    label: "Missing evidence",
    short: "missing",
    explain:
      "A part, face, datum, pose, dependency or input could not be identified uniquely (or a prerequisite was not met), so the check could not be evaluated as declared.",
  },
  execution_error: {
    label: "Execution error",
    short: "error",
    explain: "The run or the setup failed. An error is never a result: fix the cause and run again.",
  },
  proved: { label: "Proved", short: "pass", explain: "PASS as stated by the checker." },
  not_run: { label: "Not evaluated", short: "not run", explain: "Not evaluated in this result." },
};

const MISSING = new Set([
  "part_missing",
  "part_ambiguous",
  "part_match_changed",
  "part_count_changed",
  "group_member_missing",
  "group_member_ambiguous",
  "group_member_many",
  "group_member_unusable",
  "datum_unresolved",
  "pose_unresolved",
  "dependency_missing",
  "dependency_ambiguous",
  "dependency_partial",
  "dependency_count_changed",
  "dependency_cycle",
  "hinge_face_missing",
  "hinge_face_ambiguous",
  "seat_face_missing",
  "seat_face_ambiguous",
  "guide_face_missing",
  "guide_face_ambiguous",
  "tolerance_unbound",
  "input_missing",
  "seating_requirement_unmet",
  "checked_by_invalid",
  "mating_unverified",
  "usb_start_missing",
  "seat_moved",
  "hinge_moved",
  "guide_moved",
  "unknown_reference",
  // the declaration does not hold on the geometry (lane Q D16): evidence for the declared condition is missing
  "hinge_not_coaxial",
  "hinge_not_seated",
  "seat_not_seated",
  "guide_not_seated",
]);

const UNSUPPORTED = new Set([
  "seat_unsupported",
  "guide_unsupported",
  "hinge_unsupported",
  "tolerance_unsupported",
  "variation_unsupported",
  "group_unsupported",
  "tolerance_kind_mismatch",
  "tolerance_plug_without_receptacle",
  "unknown_level",
  "unsupported",
  "units_not_mm",
  "result_kind_unsupported",
  // holes of a board that this check cannot measure
  "tilted_hole",
  "stepped_hole",
  "unsupported_hole_shape",
  "non_cylindrical_wall",
]);

const ERRORS = new Set(["setup_error", "evaluation_error", "adapter_error", "internal_error"]);

export function codeCategory(code: string): FindingCategory | null {
  if (ERRORS.has(code)) return "execution_error";
  if (MISSING.has(code) || /_(missing|ambiguous|unresolved)$/.test(code)) return "missing_evidence";
  if (UNSUPPORTED.has(code) || /_unsupported$/.test(code)) return "unsupported_condition";
  return null;
}

export function findingCategory(f: Pick<Finding, "verdict" | "reasons">): FindingCategory {
  const v = String(f.verdict);
  const codes = (f.reasons ?? []).map((r) => r.code).filter(Boolean);
  if (v === "ERROR" || codes.some((c) => ERRORS.has(c))) return "execution_error";
  if (v === "FAIL") return "demonstrated_failure";
  if (v === "PASS") return "proved";
  if (v === "INCONCLUSIVE") {
    const cats = codes.map(codeCategory);
    if (cats.includes("missing_evidence")) return "missing_evidence";
    if (cats.includes("unsupported_condition")) return "unsupported_condition";
    return "incomplete_proof";
  }
  return "not_run";
}

export const ISSUE_CATEGORIES: FindingCategory[] = [
  "demonstrated_failure",
  "incomplete_proof",
  "unsupported_condition",
  "missing_evidence",
  "execution_error",
];
