/** KNOWN_ISSUES of 0.19.0: after a trial with another STEP file, "Run checks" went on with that file until the project was closed and opened again. A trial is one run. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api, ApiError } from "../api";
import { checkRevision, reportError, runProjectCheck, useStore } from "./store";

const P = "/work/lamp.toml", OWN = "/work/inputs/lamp_revA.step", TRIAL = "/mail/lamp_revB.step";
const { ask } = vi.hoisted(() => ({ ask: { go: true } }));
vi.mock("../workflow/preflight", async (original) => ({ ...(await original<object>()), previewRun: async () => ask.go }));
let sent: { inputs?: Record<string, string>; baseline?: string }[];
beforeEach(() => {
  ask.go = true;
  sent = [];
  vi.spyOn(api, "runJob").mockImplementation((async (r: (typeof sent)[number]) => (sent.push(JSON.parse(JSON.stringify(r))), { id: `j${sent.length}`, kind: "project_check", state: "running", argv: [], request: r })) as never);
  useStore.setState({ project: { path: P, name: "lamp", inputs: [{ role: "a", file: OWN, exists: true }] } as never, docs: [], activeDocPath: null, toasts: [], tried: {}, log: [] as never, jobs: [], connection: "ok" as never, runOptions: { inputs: {}, baseline: null, no_tolerance: true } });
});
afterEach(() => vi.restoreAllMocks());

it("the run after a trial is one of the project's own file, compared with nothing that belonged to the trial", async () => {
  await checkRevision("a", TRIAL);
  expect(sent).toMatchObject([{ inputs: { a: TRIAL } }]);
  await runProjectCheck();
  expect(sent).toHaveLength(2);
  expect([sent[1].inputs, sent[1].baseline]).toEqual([undefined, undefined]);
  expect(useStore.getState().runOptions.no_tolerance).toBe(true); // what the user has set for every run stays
});
it("a trial that was not started, or that the server refused, is not run by the next press either", async () => {
  ask.go = false;
  await checkRevision("a", TRIAL);
  ask.go = true;
  vi.mocked(api.runJob).mockRejectedValueOnce(new Error("busy"));
  await checkRevision("a", TRIAL);
  sent = [];
  await runProjectCheck();
  expect(sent).toHaveLength(1);
  expect(sent[0].inputs).toBeUndefined();
});
it("an error is told in words; the server's code is in the log", () => {
  reportError("Could not load x.step", new ApiError("bad_request", "it is odd", 400));
  const { toasts, log } = useStore.getState();
  expect(JSON.stringify(toasts)).not.toMatch(/bad_request|HTTP/);
  expect(toasts[0].message).toBe("Could not load x.step: it is odd");
  expect(JSON.stringify(log)).toMatch(/bad_request/);
});
