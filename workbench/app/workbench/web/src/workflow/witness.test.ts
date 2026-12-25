import { describe, expect, it } from "vitest";
import { eventTitle, incompleteEvents } from "./geometry";

// Phase 16 rc2 (review rc1 W5): a checker "first" event is titled by the checker's criterion (floor minus band, or
// interference), never "First below floor"; the core's threshold is not transferred to the checker.
describe("witness event titles", () => {
  it("names the checker's first-violation criterion", () => {
    expect(eventTitle({ kind: "first", label: "below minimum clearance" })).toBe(
      "First definite violation: below floor − band",
    );
    expect(eventTitle({ kind: "first", label: "below minimum clearance, reaching contact" })).toBe(
      "First definite violation: below floor − band, reaching contact",
    );
    expect(eventTitle({ kind: "first", label: "interference" })).toBe("First interference (checker)");
    expect(eventTitle({ kind: "first", label: "undeclared contact" })).toBe(
      "First definite violation (checker: undeclared contact)",
    );
    expect(eventTitle({ kind: "first" })).toBe("First definite violation (checker)");
    expect(eventTitle({ kind: "limiting", label: "below minimum clearance" })).toBe("Limiting case");
  });
  it("never says 'First below floor'", () => {
    for (const label of ["below minimum clearance", "interference", "", undefined, 3])
      expect(eventTitle({ kind: "first", label })).not.toMatch(/below floor\b(?! −)/);
  });
  it("keeps the checker's label on an incomplete first event", () => {
    const motion = { kind: "translation", param: { min: 0, max: 20, unit: "mm" } } as never;
    const ev = incompleteEvents(
      [{ event_id: "e1", kind: "first", label: "below minimum clearance", pose: { s_mm: 1.783752 } }],
      motion,
    );
    expect(ev).toHaveLength(1);
    expect(eventTitle(ev[0])).toBe("First definite violation: below floor − band");
  });
});
