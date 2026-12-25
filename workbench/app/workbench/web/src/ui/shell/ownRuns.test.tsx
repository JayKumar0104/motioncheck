/** Phase 19, browser review B4 and B10: what the window says of a run, by whose it is and by whether its server still answers. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { useAuthoring } from "../../authoring/store";
import { useStore } from "../../store";
import { model } from "../../test/motionFixture";
import { command, runUnavailable } from "./actions";
import { JobsDock } from "../dock/JobsDock";
import { NextStep } from "../right/NextStep";
import { TopBar } from "./TopBar";
import { EndedRunNote } from "./Workbench";

const { live } = vi.hoisted(() => ({
  /** a page drawn on the server reads the first state of a store; these tests are about the present one */
  live: (hook: { getState: () => unknown }) => Object.assign((select?: (s: unknown) => unknown) => (select ? select(hook.getState()) : hook.getState()), hook),
}));
vi.mock("../../store/store", async (original) => { const m = await original<typeof import("../../store/store")>(); return { ...m, useStore: live(m.useStore) }; });
vi.mock("../../authoring/store", async (original) => { const m = await original<typeof import("../../authoring/store")>(); return { ...m, useAuthoring: live(m.useAuthoring) }; });

const A = "/work/G13_plates/G13_plates.toml", B = "/work/latch/latch.toml", STEP = "/work/latch/latch.step";
const blank = [useStore.getState(), useAuthoring.getState()] as const;
const job = (project: string, o: object = {}) => ({ id: "j-" + project, kind: "project_check", state: "running", argv: ["check"], cwd: "/", started_at: 1, request: { kind: "project_check", project }, outputs: {}, log_tail: "", elapsed_s: 2, ...o });
const words = (e: React.ReactElement) => renderToStaticMarkup(e).replace(/<svg.*?<\/svg>/g, "").replace(/<[^>]+>/g, "|").replace(/\|+/g, "|").replace(/&#x27;/g, "'");
const put = (o: object) => {
  useStore.setState({
    project: { path: B, name: "latch", inputs: [{ role: "a", file: STEP, exists: true }], requirements: [{ id: "r" }], procedures: [] } as never,
    model: { key: "m", files: [STEP], info: model(["@1:plug"]), meshes: [] } as never, ...o } as never);
  useAuthoring.setState({ doc: { path: B, checks: [{ id: "a" }], inputs: [] } as never });
};
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => { useStore.setState(blank[0], true); useAuthoring.setState(blank[1], true); vi.restoreAllMocks(); });

it("the bar of a project shows its own state beside a run of another one, which is named and not cancelled from there", () => {
  put({ jobs: [job(A)] });
  const bar = words(<TopBar />);
  expect(bar).toMatch(/Run checks/);
  expect(bar).not.toMatch(/Cancel check/);
  expect(bar).toMatch(/G13_plates is being checked/);
  expect(bar).not.toMatch(/Checking, 2 s/);
  expect([runUnavailable(useStore.getState()), command("cancel-check").unavailable(useStore.getState())]).toEqual([null, "No check of this project is running"]);
});
it("the own run is shown and cancelled as before, also beside a foreign one", () => {
  put({ jobs: [job(A), job(B)] });
  const bar = words(<TopBar />);
  expect(bar).toMatch(/Checking, 2 s/);
  expect(bar).toMatch(/Cancel check/);
  expect(runUnavailable(useStore.getState())).toBe("The checks are running");
  expect(command("cancel-check").unavailable(useStore.getState())).toBeNull();
});
it("two foreign runs are one line", () => {
  put({ jobs: [job(A), job("/work/c/c.toml", { state: "queued" })] });
  expect(words(<TopBar />)).toMatch(/G13_plates and 1 more are being checked/);
});
it("where a foreign run can be cancelled, it says whose it is", () => {
  put({ jobs: [job(A)] });
  expect(words(<JobsDock />)).toMatch(/Cancel the run of G13_plates/);
  put({ jobs: [job(B)] });
  expect(words(<JobsDock />)).not.toMatch(/Cancel the run of/);
});
it("while the server does not answer nothing is said to be going on, and nothing can be cancelled", () => {
  put({ jobs: [job(B)], connection: "lost" });
  for (const text of [words(<TopBar />), words(<NextStep />)]) {
    expect(text).toMatch(/No answer from the run/);
    expect(text).not.toMatch(/Checking|Cancel check/);
  }
});
it("a lost run is said in its own project, with what still stands and the way to run it again", () => {
  put({ endedRuns: [{ id: "x", project: B, result: null, end: "lost" }] });
  const text = words(<EndedRunNote />);
  expect(text).toMatch(/The last run of latch was lost/);
  expect(text).toMatch(/there is no verdict of it/);
  expect(text).toMatch(/Run checks/);
  expect(text).not.toMatch(/earlier result/); // there is none
  put({ endedRuns: [{ id: "x", project: B, result: null, end: "lost" }], docs: [{ source: { path: "/r.json" }, project: { file: B }, findings: [], motions: [] }], activeDocPath: "/r.json" });
  expect(words(<EndedRunNote />)).toMatch(/The result shown is an earlier one and stands as before/);
  put({ endedRuns: [{ id: "x", project: A, result: null, end: "lost" }] });
  expect(words(<EndedRunNote />)).toBe("");
});
it("a run that finished unseen is offered while another result is on the screen, and is not called lost", () => {
  const ended = [{ id: "x", project: B, result: "/new.json", end: "finished" }], shown = (path: string) => ({ docs: [{ source: { path }, project: { file: B }, findings: [], motions: [] }], activeDocPath: path });
  put({ endedRuns: ended, ...shown("/old.json") });
  const text = words(<EndedRunNote />);
  expect(text).toMatch(/The last run of latch finished just before the Workbench server ended/);
  expect(text).toMatch(/Its result is not the one on the screen/);
  expect(text).toMatch(/Open result/);
  expect(text).not.toMatch(/lost|no verdict|stands as before|Run checks/);
  put({ endedRuns: ended, ...shown("/new.json") });
  expect(words(<EndedRunNote />)).toBe("");
});
