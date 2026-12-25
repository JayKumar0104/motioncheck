import { describe, expect, it } from "vitest";
import { findingCategory } from "./findingCategory";

const f = (verdict: string, ...codes: string[]) => ({
  verdict: verdict as never,
  reasons: codes.map((code) => ({ code, status: verdict, message: "" })),
});

describe("finding categories (display only, phase13 F1)", () => {
  it("follows the verdict first", () => {
    expect(findingCategory(f("FAIL", "below_minimum"))).toBe("demonstrated_failure");
    expect(findingCategory(f("FAIL"))).toBe("demonstrated_failure");
    expect(findingCategory(f("ERROR"))).toBe("execution_error");
    expect(findingCategory(f("PASS"))).toBe("proved");
    expect(findingCategory(f("NOT_RUN"))).toBe("not_run");
  });
  it("splits INCONCLUSIVE by its codes, missing evidence first", () => {
    expect(findingCategory(f("INCONCLUSIVE", "near_threshold"))).toBe("incomplete_proof");
    expect(findingCategory(f("INCONCLUSIVE", "search_limit"))).toBe("incomplete_proof");
    expect(findingCategory(f("INCONCLUSIVE", "stop_uncertified"))).toBe("incomplete_proof");
    expect(findingCategory(f("INCONCLUSIVE", "seat_unsupported"))).toBe("unsupported_condition");
    expect(findingCategory(f("INCONCLUSIVE", "part_missing"))).toBe("missing_evidence");
    expect(findingCategory(f("INCONCLUSIVE", "near_threshold", "datum_unresolved"))).toBe("missing_evidence");
    expect(findingCategory(f("INCONCLUSIVE", "hinge_unsupported", "group_member_ambiguous"))).toBe("missing_evidence");
    expect(findingCategory(f("INCONCLUSIVE", "brand_new_code"))).toBe("incomplete_proof");
    expect(findingCategory(f("INCONCLUSIVE", "hinge_not_coaxial"))).toBe("missing_evidence");
  });
  it("a setup error is an execution error whatever the verdict string", () => {
    expect(findingCategory(f("INCONCLUSIVE", "setup_error"))).toBe("execution_error");
  });
  it("never upgrades: a FAIL with an unsupported code stays a failure", () => {
    expect(findingCategory(f("FAIL", "tolerance_unsupported"))).toBe("demonstrated_failure");
  });
});
