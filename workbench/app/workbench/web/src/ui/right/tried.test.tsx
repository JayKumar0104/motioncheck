/** A trial is one run, and "Run checks" is about the project's own file. What could be done with the tried file on the project's page before that can still be done there: see it, take it over without a run
 * (also when the trial came to no result: parts with new names have to be chosen in the forms first), forget it, and try files of two inputs together. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { api } from "../../api";
import { adoptInput, useAuthoring } from "../../authoring/store";
import { checkRevision, closeProject, forgetTried, runProjectCheck, startRevision, useStore } from "../../store";
import { ProjectView } from "./ProjectView";

const { live } = vi.hoisted(() => ({
  live: (hook: { getState: () => unknown }) => Object.assign((select?: (s: unknown) => unknown) => (select ? select(hook.getState()) : hook.getState()), hook),
}));
vi.mock("../../store/store", async (original) => { const m = await original<typeof import("../../store/store")>(); return { ...m, useStore: live(m.useStore) }; });
vi.mock("../../authoring/store", async (original) => { const m = await original<typeof import("../../authoring/store")>(); return { ...m, useAuthoring: live(m.useAuthoring) }; });
vi.mock("../../workflow/preflight", async (original) => ({ ...(await original<object>()), previewRun: async () => true }));
const P = "/work/lamp.toml", inputs = [{ role: "a", file: "/work/inputs/lamp_A.step", exists: true }, { role: "b", file: "/work/inputs/card_A.step", exists: true }];
const doc = { path: P, name: "lamp", sha256: "1", checks: [], procedures: [], states: [], parts: [], groups: [], preserved: [], inputs } as never;
const [blank, empty] = [useStore.getState(), useAuthoring.getState()];
let sent: { inputs?: Record<string, string> }[];
beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  sent = [];
  vi.spyOn(api, "runJob").mockImplementation((async (r: (typeof sent)[number]) => (sent.push(JSON.parse(JSON.stringify(r))), { id: `j${sent.length}`, kind: "project_check", state: "running", argv: [], request: r })) as never);
  useStore.setState({ project: { path: P, name: "lamp", inputs } as never, docs: [], activeDocPath: null, connection: "ok" as never, jobs: [] });
  useAuthoring.setState({ doc });
});
afterEach(() => (useStore.setState(blank, true), useAuthoring.setState(empty, true), vi.restoreAllMocks()));
const page = () => renderToStaticMarkup(<ProjectView />).replace(/<[^>]+>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ");

it("names the file that was tried, and what Run checks checks", async () => {
  expect(page()).not.toMatch(/Tried last|STEP together with/);
  await checkRevision("a", "/mail/lamp_B.step");
  expect(page()).toMatch(/Tried last: lamp_B\.step \. The project keeps lamp_A\.step, and Run checks checks that one\. Make it the project's file Drop it Check the next revision…/);
  await runProjectCheck();
  expect(sent.map((r) => r.inputs)).toEqual([{ a: "/mail/lamp_B.step" }, undefined]);
  expect(page()).toMatch(/Tried last: lamp_B/);
});
it("a trial that the server refused can be taken over all the same, without a run", async () => {
  vi.mocked(api.runJob).mockRejectedValueOnce(new Error("no part is called lid"));
  await checkRevision("a", "/mail/lamp_B.step");
  expect(page()).toMatch(/Tried last: lamp_B/);
  const apply = vi.spyOn(api, "authoringApply").mockResolvedValue({ ok: true, removed: [], problems: [], document: { ...(doc as object), sha256: "2" } } as never);
  vi.spyOn(api, "project").mockRejectedValue(new Error("offline"));
  expect(await adoptInput("a", useStore.getState().tried.a)).toBe(true);
  expect(apply.mock.calls[0][0]).toMatchObject({ action: { op: "set_input", role: "a", path: "/mail/lamp_B.step" }, commit: true });
  expect(sent).toEqual([]);
  expect(useStore.getState().tried).toEqual({});
});
it("can be dropped, and goes with its project", async () => {
  await checkRevision("a", "/mail/lamp_B.step");
  forgetTried("a");
  expect(page()).not.toMatch(/Tried last/);
  await checkRevision("a", "/mail/lamp_B.step");
  closeProject();
  expect(useStore.getState().tried).toEqual({});
});
it("files of two inputs can be tried together, only when that was chosen, and the chooser says so", async () => {
  await checkRevision("a", "/mail/lamp_B.step");
  expect(page()).toMatch(/Check a revised STEP together with lamp_B\.step…/);
  startRevision("b");
  expect(useStore.getState().fileDialog!.title).toBe("Revised STEP file in place of card_A.step");
  startRevision("b", { a: "/mail/lamp_B.step" });
  expect(useStore.getState().fileDialog!.title).toBe("Revised STEP file in place of card_A.step, tried together with lamp_B.step");
  await checkRevision("b", "/mail/card_B.step");
  await checkRevision("b", "/mail/card_B.step", { a: "/mail/lamp_B.step" });
  expect(sent.slice(1).map((r) => r.inputs)).toEqual([{ b: "/mail/card_B.step" }, { a: "/mail/lamp_B.step", b: "/mail/card_B.step" }]);
});
