/** Found by the first walk that opened the recorded examples: every one of them stood there without its model, because the record names a folder of the machine that made it,
 * while the STEP file lay beside the result. It is taken from there, and only when its bytes are the recorded ones. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { EvidenceDoc } from "../contract";
import { api, ApiError } from "../api";
import { client } from "../workflow/api";
import { model } from "../test/motionFixture";
import { docBinding, openEvidence, useStore } from "./index";

const path = "/app/examples/designer/revA.json", BESIDE = "/app/examples/designer/revA.step";
let STEP = "";
const doc = () => ({ source: { path, sha256: "r", kind: "motioncheck.project_result" }, project: { name: "d", file: "/opt/made/here/d.toml" }, inputs: [{ slot: 1, role: "a", file: STEP, sha256: "good" }], findings: [{ id: "f", verdict: "FAIL", parts: [], reasons: [], faces: [] }], motions: [], warnings: [], unsupported: [], verdict: { overall: "FAIL" } }) as unknown as EvidenceDoc;
let there = "good", asked: string[][] = [];
beforeEach(() => {
  [there, asked] = ["good", []];
  STEP = `/opt/made/here/${Math.random()}/revA.step`; // another place each time: the page keeps the models that it has read
  useStore.setState({ docs: [], stale: {}, project: null, activeDocPath: null, model: null, toasts: [], connection: "ok" });
  vi.spyOn(api, "project").mockRejectedValue(new ApiError("not_found", "gone", 404));
  vi.spyOn(api, "mesh").mockResolvedValue({ solids: [] } as never);
  vi.spyOn(client, "claim").mockImplementation((() => new Promise(() => undefined)) as never);
  vi.spyOn(client, "load").mockImplementation((async (_p: string, project: string | null, generation: number) => ({ document: doc(), withheld: null, claim: { schema: "motioncheck.workbench-claim/1", path, sha256: "r", status: "imported", current: false, origin: "imported", credit: false, reasons: [], generation, project: { requested: project } } })) as never);
  vi.spyOn(api, "loadModel").mockImplementation(async (files: string[]) => {
    asked.push(files);
    if (files[0] !== BESIDE || !there) throw new ApiError("not_found", "no such file or folder: " + files[0], 404);
    const info = model(["@1:a"]);
    return { ...info, model_id: there + Math.random(), files: [{ ...info.files[0], slot: 1, path: BESIDE, sha256: there }] };
  });
});
afterEach(() => vi.restoreAllMocks());

it("takes the file beside the result when it is the recorded one", async () => {
  await openEvidence(path);
  await vi.waitFor(() => expect(useStore.getState().model?.info.files[0].path).toBe(BESIDE));
  expect(asked).toEqual([[STEP], [BESIDE]]);
  expect(docBinding(useStore.getState())).toMatchObject({ ok: true, byDigestOnly: true }); // and it says that the folder is another one
});
it("never another file of that name", async () => {
  there = "other";
  await openEvidence(path);
  await vi.waitFor(() => expect(useStore.getState().toasts.some((t) => /Could not load revA\.step/.test(t.message))).toBe(true));
  expect(useStore.getState().model).toBeNull();
});
