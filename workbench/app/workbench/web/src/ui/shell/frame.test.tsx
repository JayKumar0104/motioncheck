/** Phase 19: the whole window, drawn once in its main states: one bar, one tree, one inspector, one line; the panels are there only with something to show. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useStore } from "../../store";
import { doc, model } from "../../test/motionFixture";
import { Workbench } from "./Workbench";

vi.mock("../../store/store", async (importOriginal) => {
  const m = await importOriginal<typeof import("../../store/store")>();
  const now = (select?: (s: unknown) => unknown) => (select ? select(m.useStore.getState()) : m.useStore.getState());
  return { ...m, useStore: Object.assign(now, m.useStore) };
});
const blank = useStore.getState();
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => {
  useStore.setState(blank, true);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
const draw = (w = 1440, h = 900) => {
  vi.stubGlobal("window", { innerWidth: w, innerHeight: h, addEventListener: () => undefined, removeEventListener: () => undefined });
  const html = renderToStaticMarkup(<Workbench />);
  expect(html).not.toContain("application error");
  return html;
};
const count = (html: string, what: RegExp) => (html.match(what) ?? []).length;
const openModel = () => useStore.setState({ model: { key: "m", files: ["/work/a.step"], info: model(["@1:plug", "@1:boss"]), meshes: [] }, viewerStatus: "ready" });
const openResult = () => {
  const d = doc();
  openModel();
  useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: d.findings[0].id, activeMotionId: d.motions[0].id, motionValue: 1.78, rightTab: "findings", dockTab: "motion", layout: { ...blank.layout, dockCollapsed: false } });
};

it("at the start: the start panel, and no empty panels around it", () => {
  const h = draw();
  expect(h).toContain("Open STEP…");
  expect(count(h, /<aside/g)).toBe(0);
  expect(count(h, /class="mc-dock"/g)).toBe(0);
});
it("with a finding: one bar, one tree, one inspector, one panel below, one line, and no row of tabs", () => {
  openResult();
  const h = draw();
  expect([count(h, /class="mc-topbar"/g), count(h, /<aside/g), count(h, /class="mc-dock"/g), count(h, /class="mc-status"/g)]).toEqual([1, 2, 1, 1]);
  expect(count(h, /role="tab(list)?"/g)).toBe(0);
  for (const word of ["First violation", "No gap left", "Technical evidence", "guaranteed at least", "Required"]) expect(h).toContain(word);
});
it("every tool of the view has its name in words", () => {
  openModel();
  const h = draw(1024, 700);
  const tools = h.slice(h.indexOf('aria-label="View tools"'));
  for (const name of ["Select", "Fit", "Orient", "Hide", "Isolate", "Show all", "Section", "Measure", "Reset"]) expect(tools).toContain(`<span>${name}`);
});
it("without a 3D view the finding, its numbers and the plot are still there", () => {
  openResult();
  useStore.setState({ viewerStatus: "unavailable", viewerError: "no WebGL" });
  const h = draw();
  expect(h).toContain("This browser shows no 3D view");
  expect(h).toContain('data-testid="sentence"');
  expect(h).toContain('class="mc-plot"');
  expect(h).not.toContain('aria-label="View tools"');
});
it("a lost context offers to start the view again", () => {
  openModel();
  useStore.setState({ viewerStatus: "lost" });
  expect(draw()).toContain("Start the 3D view again");
});
it("in a small window (or at 200% zoom) tree and inspector share one side", () => {
  openResult();
  const h = draw(720, 450);
  expect(count(h, /<aside/g)).toBe(1);
  expect(h).toContain('aria-label="Side panel"');
});
it("a server that is gone is said, and nothing on the page is called current or guaranteed by the chip", () => {
  openResult();
  useStore.setState({ connection: "lost" });
  const h = draw();
  expect(h).toContain("The Workbench server is not answering.");
  expect(h).toMatch(/data-testid="claim-chip"[^>]*aria-label="[^"]*as recorded, not re-verified/);
});
