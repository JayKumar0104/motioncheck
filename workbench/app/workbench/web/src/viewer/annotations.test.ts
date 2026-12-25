/** Names over the model must not cover one another: a file's name says whose number stands beside it. */
import { describe, expect, it, vi } from "vitest";
import { Annotations, type WorldLabel } from "./annotations";

type Box = { x: number; y: number; w: number; h: number };

/** A 2D context that keeps the boxes that are drawn (each begins at its left upper corner) and the words that follow in each. */
function pen() {
  const boxes: (Box & { words: string[] })[] = [];
  let start: [number, number] = [0, 0], far: [number, number] = [0, 0], arcs = 0;
  const g = {
    beginPath: () => { arcs = 0; far = [-Infinity, -Infinity]; },
    moveTo: (x: number, y: number) => { start = [x, y]; },
    lineTo: () => {},
    arcTo: (x: number, y: number) => { arcs++; far = [Math.max(far[0], x), Math.max(far[1], y)]; },
    closePath: () => { if (arcs === 4) boxes.push({ x: Math.min(start[0], far[0]), y: start[1], w: far[0] - start[0], h: far[1] - start[1], words: [] }); },
    arc: () => {}, fill: () => {}, stroke: () => {}, save: () => {}, restore: () => {}, setLineDash: () => {}, strokeText: () => {},
    measureText: (t: string) => ({ width: t.length * 7 }),
    fillText: (t: string) => { boxes[boxes.length - 1]?.words.push(t); },
  };
  return { g: g as unknown as CanvasRenderingContext2D, boxes };
}
const cover = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe("names over the model", () => {
  for (const [w, h] of [[886, 623], [520, 423]] as const)
    it(`the earlier file's name, the names of the parts and the gap stand clear of one another at ${w} by ${h}`, () => {
      vi.stubGlobal("document", { createElement: () => ({ style: {}, getContext: () => null }) });
      const a = new Annotations();
      a.resize(w, h, 1);
      const names: WorldLabel[] = [
        { pos: [w * 0.5, h * 0.55, 0], text: "housing", color: "#fff", name: true },
        { pos: [w * 0.42, h * 0.62, 0], text: "slide_tray", color: "#fff", name: true },
        { pos: [w * 0.42, h * 0.62, 0], text: "receiver_2026-11.step, before", color: "#a7f", pill: true },
      ];
      a.labels = names;
      a.needs = 0.5;
      a.measurement = { a: "slide_tray", b: "housing", distance_mm: 1, point_a_mm: [w * 0.38, h * 0.76, 0], point_b_mm: [w * 0.38 + 3, h * 0.76, 0], exact: true } as unknown as Annotations["measurement"];
      const { g, boxes } = pen();
      a.paint(g, (p) => [p[0]!, p[1]!]);
      expect(boxes.map((b) => b.words[0])).toEqual(["housing", "slide_tray", "receiver_2026-11.step, before", "1.000 mm"]);
      for (const [i, one] of boxes.entries()) for (const other of boxes.slice(i + 1)) expect([one.words[0], other.words[0], cover(one, other)]).toEqual([one.words[0], other.words[0], false]);
      const shape = { x: w * 0.42 - 16, y: h * 0.62 + 2, w: 32, h: 20 };
      for (const one of boxes) expect([one.words[0], cover(one, shape)]).toEqual([one.words[0], false]); // nor does one cover the earlier shape
      vi.unstubAllGlobals();
    });
});
