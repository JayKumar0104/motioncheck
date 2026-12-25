import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Guide } from "../ui/workflow/Guide";
import { useFlow, change } from "./modules";
import type { Phase, Review } from "./logic";

// SSR normally reads the initial Zustand store. Supply each test's snapshot instead.
vi.mock("./modules", async (importOriginal) => {
  const m = await importOriginal<typeof import("./modules")>();
  return {
    ...m,
    useFlow: Object.assign(
      (select?: (s: ReturnType<typeof m.useFlow.getState>) => unknown) =>
        select ? select(m.useFlow.getState()) : m.useFlow.getState(),
      m.useFlow,
    ),
  };
});
function render(phase: Phase, review?: Review) {
  change((s) => ({ step: 2, runs: { ...s.runs, autoscan: { phase, binding: "", review } } }));
  return renderToStaticMarkup(<Guide />);
}
describe("Guide states", () => {
  it("renders the STEP entry", () => expect(renderToStaticMarkup(<Guide />)).toContain("Open STEP"));
  it("offers cancel and progress during work", () => {
    const html = render("busy");
    expect(html).toContain("<progress");
    expect(html).toContain("Cancel");
  });
  it.each(["cancelled", "error", "unavailable"] as const)("renders %s", (state) =>
    expect(render(state)).toContain(state.toUpperCase()),
  );
  it("keeps PARTIAL visible on empty coverage and with hundreds of rows", () => {
    const r = {
      module: { name: "autoscan" },
      coverage: { checked: 0, skipped: 100, unresolved: 5, notes: ["Budget exhausted"] },
      inputs: [],
      groups: [],
      findings: [],
    } as unknown as Review;
    const html = render("partial", r);
    expect(html).toContain("PARTIAL · 0 recorded");
    expect(html).toContain("Budget exhausted");
    expect(html).not.toContain("PASS");
    const dense = render("partial", {
      ...r,
      findings: Array.from({ length: 500 }, (_, i) => ({
        id: String(i),
        check: String(i),
        title: "row",
        what_happened: "review",
      })),
    });
    expect(dense).toContain("500 recorded");
    expect(dense.match(/<summary>/g)?.length).toBeLessThan(12);
  });
  it("says how to get a missing module back, and offers no scan", () => {
    const missing = { available: false, reason: "MC_MODULES_ROOT is not set" } as never;
    change({ step: 1, module: "autoscan", availability: { autoscan: missing } });
    const html = renderToStaticMarkup(<Guide />);
    expect(html).toContain("Unzip the whole Workbench again");
    expect(html).toMatch(/<button disabled="" class="wf-primary">Run AutoScan/);
    change({ step: 2, availability: undefined });
  });
  it("shows scoped module descriptions", () => {
    useFlow.setState({ module: "ecad" });
    expect(renderToStaticMarkup(<Guide />)).toContain("module-specific");
    useFlow.setState({ module: "printability" });
    expect(renderToStaticMarkup(<Guide />)).toContain("No print approval");
  });
});
