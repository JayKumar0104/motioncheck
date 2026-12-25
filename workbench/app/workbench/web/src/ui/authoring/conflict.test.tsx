/** Phase 19, browser review B8: where the form says "reload it before editing", the button for it stands beside the words; nowhere else. */
import { afterEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { startNew, useAuthoring } from "../../authoring/store";
import { EditorPanel } from "./EditorPanel";

const { live } = vi.hoisted(() => ({
  live: (hook: { getState: () => unknown }) => Object.assign((select?: (s: unknown) => unknown) => (select ? select(hook.getState()) : hook.getState()), hook),
}));
vi.mock("../../store/store", async (original) => { const m = await original<typeof import("../../store/store")>(); return { ...m, useStore: live(m.useStore) }; });
vi.mock("../../authoring/store", async (original) => { const m = await original<typeof import("../../authoring/store")>(); return { ...m, useAuthoring: live(m.useAuthoring) }; });
const blank = useAuthoring.getState();
afterEach(() => { useAuthoring.setState(blank, true); vi.restoreAllMocks(); });

it("offers the reload for a conflict, and for no other error", () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  useAuthoring.setState({ doc: { path: "/work/p.toml", sha256: "1", checks: [], procedures: [], states: [], parts: [], groups: [], inputs: [] } as never });
  startNew("clearance");
  const text = (code: string) => {
    useAuthoring.setState({ editor: { ...useAuthoring.getState().editor!, busy: false, error: { code, message: "the project file changed on disk since it was opened; reload it before editing" } } });
    return renderToStaticMarkup(<EditorPanel />);
  };
  const [body, foot] = text("conflict").split('class="mc-editor__foot"');
  expect(foot).toMatch(/reload it before editing.*Reload the project/s); // the foot is always in view; the rest of the form scrolls
  expect(body).not.toMatch(/Reload the project/); // one button, not two
  expect(text("binding")).not.toMatch(/Reload the project/);
});
