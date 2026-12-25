/** Phase 19: Enter in a dialog that has just opened must not close it. The first control in the document is the Close button of the title line. */
import { expect, it } from "vitest";
import { firstFocus } from "./overlays";

/** answers like a dialog in which these selectors' parts are present */
const dialog = (...has: ("field" | "body button" | "primary" | "foot button")[]) => {
  const at = (q: string) =>
    q.startsWith(".mc-dialog__body :is(") ? "field" : q.startsWith(".mc-dialog__body button") ? "body button" : q.includes("__foot .mc-btn--primary") ? "primary" : q.startsWith(".mc-dialog__foot") ? "foot button" : "close";
  return { querySelector: (q: string) => (at(q) === "close" || (has as string[]).includes(at(q)) ? at(q) : null) } as unknown as ParentNode;
};
it("starts in the content, then in the foot, and on Close only when there is nothing else", () => {
  expect(firstFocus(dialog("field", "body button", "primary", "foot button"))).toBe("field");
  expect(firstFocus(dialog("body button", "primary", "foot button"))).toBe("body button");
  expect(firstFocus(dialog("primary", "foot button"))).toBe("primary");
  expect(firstFocus(dialog("foot button"))).toBe("foot button");
  expect(firstFocus(dialog())).toBe("close");
});
