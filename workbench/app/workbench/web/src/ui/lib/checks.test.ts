import { expect, it } from "vitest";
import { aboutCheck, directionText } from "./checks";

const c = (form: string, parts: object, values: object, summary = "as the server says") => ({ form, summary, spec: { parts, values } }) as never;
it("tells a check in words, not in vectors", () => {
  expect(aboutCheck(c("move", { moving: [{ group: "cartridge" }] }, { direction: [1, 0, 0], from_mm: 0, to_mm: 50, min_clearance_mm: 0.3 }))).toBe("0.300 mm: cartridge out along +X, 50 mm");
  expect(aboutCheck(c("move", { moving: [{ alias: "module" }] }, { direction: [0, 0, -1], from_mm: -27, to_mm: 0 }))).toBe("module in along −Z, 27 mm");
  expect(aboutCheck(c("clearance", { parts: [{ alias: "window" }], against: "*" }, { min_clearance_mm: 0.5 }))).toBe("0.500 mm: window to every other part");
  expect(aboutCheck(c("slide", {}, {}))).toBe("as the server says");
});
it("a direction that is no axis keeps its numbers", () => {
  expect(directionText([0.6, 0, -0.8])).toBe("(0.60, 0.00, −0.80)");
  expect(directionText(undefined)).toBe("");
});
