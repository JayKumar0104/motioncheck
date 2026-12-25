/** Phase 18: a section plane that lies in a face of a part. */
import { Box3, Vector3 } from "three";
import { expect, it } from "vitest";
import { SectionLayer } from "./section";

const box = new Box3(new Vector3(0, 0, 0), new Vector3(90, 60, 32));
const cut = (offset_mm: number, flip: boolean) => {
  const s = new SectionLayer();
  s.set({ enabled: true, normal: [0, 1, 0], offset_mm, flip, cap: true }, box);
  return s;
};
const clipped = (s: SectionLayer, y: number) => s.clip[0].distanceToPoint(new Vector3(10, y, 10)) < 0;

it.each([false, true])("cuts the face off and keeps the material behind it (flip %s)", (flip) => {
  const s = cut(28, flip), kept = flip ? 28.01 : 27.99, away = flip ? 27.99 : 28.01;
  expect(clipped(s, 28)).toBe(true); // the whole face, not some of its pixels
  expect(clipped(s, kept)).toBe(false);
  expect(clipped(s, away)).toBe(true);
});
it("does not count a point in the plane as removed, and leaves the offset alone", () => {
  const s = cut(28, false);
  expect(s.removes(new Vector3(10, 28, 10))).toBe(false);
  expect(s.removes(new Vector3(10, 28.01, 10))).toBe(true);
  expect(s.state.offset_mm).toBe(28);
});
