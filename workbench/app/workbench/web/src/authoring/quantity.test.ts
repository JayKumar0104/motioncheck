/** Phase 17 (lane reh, F4): a comma is a decimal point in one country and nothing in another. "0,25 mm" was read as 25 mm. */
import { expect, it } from "vitest";
import { parseQuantity } from "./forms";

it("never guesses what a comma means", () => {
  for (const text of ["0,25 mm", "0,5", "1,234.5", "1,250 mm"])
    expect(parseQuantity(text, "length")).toEqual({ error: "a decimal point, and no commas (0.25, 1250.5)" });
  expect(parseQuantity("0.25 mm", "length")).toEqual({ value: 0.25, unit: "mm" });
});
