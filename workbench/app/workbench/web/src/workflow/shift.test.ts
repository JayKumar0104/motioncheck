/** Audit of rc3, finding 1: a gap that is there only at a shift of the board is not drawn between parts that stand elsewhere, and the page says so. */
import { expect, it } from "vitest";
import { ecadWhere, shiftText } from "./logic";

const name = (k: string) => k.replace(/^@\d+:/, "");
it("says at which shift the gap is, and that the view does not show it", () => {
  expect(shiftText({ solids: ["@2:J1", "@1:wall_x"], shift_mm: [0.2, 0, 0], shifted: ["@2:J1"] }, name)).toBe(
    "This gap is there when J1 stands X +0.200 mm from the drawn place. The view shows the parts as drawn and marks the two parts, not that gap.");
  expect(shiftText({ shift_mm: [0.2, -0.1, 0] }, name)).toMatch(/when the board stands X \+0\.200 mm, Y −0\.100 mm from/);
  expect(shiftText({ shift_mm: [0.2, 0, 0], shifted: ["board", "component:J1"] }, name)).toMatch(/^This gap is there when the board with J1 stands X \+0\.200 mm from/); // as the module names them
});
it("says nothing for a gap as drawn, or for odd contents", () => {
  for (const w of [undefined, {}, { shift_mm: [0, 0, 0] }, { shift_mm: [0.1, 0] }, { shift_mm: "x" }, { shift_mm: [NaN, 0, 0] }]) expect(shiftText(w as never, name)).toBeNull();
});
it("the shifted parts get the names of the open model, like the others", () => {
  const info = { files: [{ slot: 1, sha256: "e" }], solids: [{ key: "@1:lid", slot: 1, path: "lid", node_path: "box/lid" }, { key: "@1:J1", slot: 1, path: "J1", node_path: "box/J1" }] };
  expect(ecadWhere({ solids: ["box/lid", "box/J1"], shifted: ["box/J1"], shift_mm: [0.2, 0, 0] }, [{ role: "enclosure", sha256: "e" }], info)).toMatchObject({ solids: ["@1:lid", "@1:J1"], shifted: ["@1:J1"], shift_mm: [0.2, 0, 0] });
});
