/** Critic's third look, 1: in the view "Before" the parts and the model were those of the file that failed, and the list of checks beside them said PASS, with the
 * mark at 4.06 mm of the other file. Whatever carries a verdict or a number belongs to the same result as the model. */
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { api } from "../api";
import type { EvidenceDoc, Motion } from "../contract";
import { doc, LID, LID_PROFILE, model, motion } from "../test/motionFixture";
import { client } from "../workflow/api";
import { eventInView } from "./logic";
import * as store from "./store";

const { useStore } = store;
const blank = useStore.getState();
const KEYS = ["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:housing"], P = "/w/p.toml";
const settle = async () => { for (let i = 0; i < 80; i++) await Promise.resolve(); await new Promise((r) => setTimeout(r, 0)); for (let i = 0; i < 40; i++) await Promise.resolve(); };
const info = (file: string, sha: string) => { const m = model(KEYS, {}, sha); m.files[0] = { ...m.files[0], path: file, sha256: sha }; return m; };
const result = (name: string, file: string, sha: string, verdict: string, at: number, mm: number): EvidenceDoc => {
  const d = doc(motion({ first: null, limiting: { pair: LID, profile: LID_PROFILE, at, mm } }));
  return { ...d, source: { ...d.source, path: `/w/results/${name}.json`, sha256: name }, project: { name: "p", file: P }, inputs: [{ slot: 1, role: "a", file, sha256: sha }], verdict: { overall: verdict }, findings: d.findings.map((f) => ({ ...f, verdict })) } as unknown as EvidenceDoc;
};
const NOV = result("nov", "/w/inputs/nov.step", "sha-nov", "FAIL", 4.375, 0.2);
const cmp = { before: { file: "nov.json", inputs: [{ slot: 1, file: "/w/inputs/nov.step" }], verdict: "FAIL" }, after: { inputs: [{ slot: 1, file: "/mail/dec.step" }], verdict: "PASS" }, headline: "", counts: {}, rows: [], parts: [], procedures: [], verified_fixes: [], unverified_resolutions: [] };
const DEC = { ...result("dec", "/mail/dec.step", "sha-dec", "PASS", 4.0625, 0.8), comparison: cmp } as unknown as EvidenceDoc;
/** Everything on screen that carries a verdict or a number, as the page takes it. */
const screen = () => {
  const s = useStore.getState(), d = store.activeDoc(s), f = store.activeFinding(s), m = store.activeMotion(s) as Motion | null;
  return { model: s.model?.files[0].split("/").pop(), of: d?.inputs[0].file.split("/").pop() ?? null, verdict: d?.verdict.overall ?? null, check: f?.verdict ?? null, at: m ? eventInView(f, m, s.motionValue, s.motionEvent)?.mark.value : null, fits: store.viewFits(s), compared: store.comparisonDoc(s)?.source.path.split("/").pop() ?? null };
};
beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.spyOn(api, "loadModel").mockImplementation((async (f: string[]) => info(f[0], f[0].includes("nov") ? "sha-nov" : "sha-dec")) as never);
  vi.spyOn(api, "mesh").mockResolvedValue({ solids: [] } as never);
  vi.spyOn(client, "claim").mockRejectedValue(new Error("offline"));
  useStore.setState({ project: { path: P, name: "p", inputs: [{ role: "a", file: "/w/inputs/nov.step", exists: true }], requirements: [], procedures: [] } as never, docs: [DEC], activeDocPath: DEC.source.path, model: { key: "dec", files: ["/mail/dec.step"], info: info("/mail/dec.step", "sha-dec"), meshes: [] }, viewerStatus: "ready", rightTab: "findings", dockTab: "compare" });
  store.selectFinding(DEC.findings[0].id, { frame: false });
  store.setDockTab("compare");
});
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});
const AFTER = { model: "dec.step", of: "dec.step", verdict: "PASS", check: "PASS", at: 4.0625, fits: true, compared: "dec.json" };
const BEFORE = { model: "nov.step", of: "nov.step", verdict: "FAIL", check: "FAIL", at: 4.375, fits: true, compared: "dec.json" };

it("Before, After, Both: the verdict, the check, the place of the mark and the model are always of one and the same file", async () => {
  vi.spyOn(client, "load").mockResolvedValue(NOV as never);
  expect(screen()).toEqual(AFTER);
  // not only at the end: at no moment a verdict of one file with the model of the other, unless the page knows it (viewFits is false, and nothing is shown)
  const wrong: unknown[] = [];
  const off = useStore.subscribe(() => { const x = screen(); if (x.of && x.model && x.of !== x.model && x.fits) wrong.push(x); });
  await store.setRevisionView("before");
  await settle();
  expect(screen()).toEqual(BEFORE);
  expect([useStore.getState().dockTab, useStore.getState().rightTab]).toEqual(["compare", "findings"]); // the comparison stays on screen
  await store.setRevisionView("overlay");
  await settle();
  expect([screen(), store.bothOf(useStore.getState())]).toEqual([AFTER, "dec.step"]); // the later file is the solid one, and it is named
  await store.setRevisionView("before");
  await store.setRevisionView("after");
  await settle();
  expect([screen(), store.bothOf(useStore.getState())]).toEqual([AFTER, null]);
  off();
  expect(wrong).toEqual([]);
});
it("the earlier result cannot be read, or is of another file: its model is shown without any verdict, never with the later one's", async () => {
  for (const answer of [Promise.reject(new Error("gone")), Promise.resolve(result("x", "/w/other.step", "o", "PASS", 1, 1))]) {
    answer.catch(() => undefined);
    vi.spyOn(client, "load").mockReturnValue(answer as never);
    await store.setRevisionView("before");
    await settle();
    expect(screen()).toEqual({ model: "nov.step", of: null, verdict: null, check: null, at: null, fits: true, compared: "dec.json" });
    await store.setRevisionView("after");
    await settle();
    expect(screen()).toMatchObject({ model: "dec.step", verdict: "PASS", compared: "dec.json" });
  }
});
it("another result, another project or closing the comparison leaves its earlier side, too", async () => {
  vi.spyOn(client, "load").mockResolvedValue(NOV as never);
  await store.setRevisionView("before");
  store.closeDoc(DEC.source.path);
  expect([useStore.getState().comparedIn, useStore.getState().revisionView, screen().of]).toEqual([null, "after", "nov.step"]);
  await store.setActiveDoc(NOV.source.path);
  await settle();
  expect(screen()).toEqual({ ...BEFORE, compared: null, check: null, at: null }); // opened as a result of its own: nothing is selected yet
});
