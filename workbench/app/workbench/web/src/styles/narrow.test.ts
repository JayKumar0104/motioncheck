/** Phase 19, browser review B7: at 200 % zoom the third number of a finding ended outside the window. The three stand beside each other as long as they fit and go
 * below each other when they do not; none is held on one line that is longer than its box. (Where they land is measured in the browser: lanes/cqux/steps.mjs, room.) */
// @ts-expect-error the page has no Node types; this test runs in Node, and vitest empties style files that are imported
import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const css: string = readFileSync(new URL("./inspector.css", import.meta.url), "utf8");
const rule = (selector: string) => css.split("\n").filter((l) => l.startsWith(selector + " {")).join(" ");

it("the numbers of a finding wrap, and are never cut or held on one line", () => {
  expect(rule(".mc-room dl")).toMatch(/display: flex/);
  expect(rule(".mc-room dl")).toMatch(/flex-wrap: wrap/);
  expect(rule(".mc-room dl > div")).toMatch(/min-width: 0/);
  expect(rule(".mc-room dd")).not.toMatch(/nowrap|overflow: hidden|ellipsis/);
});
/** Seen on a picture at 720x450 (Dec 24, 20:48): "Cancel" ended outside the window beside "Save" and "Save and run". */
it("the buttons at the foot of a form go to a second line when they do not fit", () => {
  expect(rule(".mc-editor__foot .row")).toMatch(/flex-wrap: wrap/);
});
