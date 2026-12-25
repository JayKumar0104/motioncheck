/** Phase 19, browser review B13: after a form was opened and after a run the keyboard was on the page's body, not in the form or the finding. */
import { afterEach, expect, it } from "vitest";
import { nowhere, press, targetOf } from "./follow";

const body = { id: "body" }, at = (activeElement: unknown) => ({ activeElement, body }) as unknown as Document;
const inside = (...of: string[]) => ({ isConnected: true, closest: (q: string) => (q.split(", ").some((x) => of.includes(x)) ? {} : null) }) as unknown as Element;
afterEach(() => press(null));
it("the keyboard is moved only when nothing holds it: never out of a field, a menu or a dialog", () => {
  expect(nowhere(at(body))).toBe(true);
  expect(nowhere(at(null))).toBe(true);
  expect(nowhere(at({ isConnected: false }))).toBe(true); // it was in the form that has closed
  expect(nowhere(at({ isConnected: true, tagName: "INPUT" }))).toBe(false);
  expect(nowhere(at({ isConnected: true, tagName: "BUTTON" }))).toBe(false);
});
it("nor while the user is at work with the mouse in the 3D view or the plot; a press elsewhere, or a key since then, does not count", () => {
  for (const place of [".mc-viewport", ".mc-dock"]) {
    press(inside(place));
    expect(nowhere(at(body)), place).toBe(false);
  }
  press(inside(".mc-topbar"));
  expect(nowhere(at(body))).toBe(true);
  press(inside(".mc-viewport"));
  press(null); // a key
  expect(nowhere(at(body))).toBe(true);
});
it("a form gets it on its first control, a finding on the panel, so that Space still plays the movement; other views have their own rule", () => {
  const first = { id: "first" }, panel = { querySelector: (q: string) => (q.startsWith(".mc-editor__body") ? first : null) } as unknown as HTMLElement;
  expect(targetOf("editor", panel)).toBe(first);
  expect(targetOf("finding", panel)).toBe(panel);
  for (const v of ["next", "findings", "part", "module"]) expect(targetOf(v, panel)).toBeNull();
});
