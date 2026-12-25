/** Phase 19: after "Save and run" the finding came up under the resting pointer, and the tip of the button that now stood there covered the finding's words. */
import { act } from "react";
import type { Root } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { installDom } from "../../test/miniDom";

let root: Root | null = null;
afterEach(async () => {
  if (root) await act(async () => root!.unmount());
  root = null;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("a tip shows what the pointer was moved to, never what came under it while it rested after a press", async () => {
  const document = installDom(vi.stubGlobal, 1440, 900);
  const [{ createRoot }, { TooltipLayer }] = await Promise.all([import("react-dom/client"), import("./overlays")]);
  const host = document.createElement("div");
  document.body.appendChild(host);
  await act(async () => {
    root = createRoot(host as unknown as Element);
    root.render(<TooltipLayer />);
  });
  vi.useFakeTimers();
  const button = (tip: string) => {
    const b = document.createElement("button");
    b.setAttribute("data-tip", tip);
    return { closest: () => b };
  };
  const send = (kind: string, x: number, target: unknown) => act(async () => {
    for (const f of [...(document.listeners.get(kind) ?? [])]) f({ clientX: x, clientY: 850, target });
    vi.advanceTimersByTime(1000);
  });
  const save = button("Saves the check and runs it"), revise = button("Choose the revised export");
  await send("pointerover", 1270, save);
  expect(document.body.textContent).toContain("Saves the check");
  await send("pointerdown", 1270, save);
  expect(document.body.textContent).toBe("");
  await send("pointerover", 1270, revise); // the page has changed under the pointer
  await send("pointermove", 1272, revise); // a hand that trembles
  expect(document.body.textContent).toBe("");
  await send("pointermove", 1290, revise); // now it is asked about
  expect(document.body.textContent).toContain("Choose the revised export");
  await send("pointerdown", 1290, revise);
  await send("pointermove", 1300, revise); // the button that was pressed itself: its tip does not come back over what it has opened
  expect(document.body.textContent).toBe("");
  await send("pointerover", 1000, save); // and everything works as before
  expect(document.body.textContent).toContain("Saves the check");
});
