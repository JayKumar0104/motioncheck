/**
 * Phase 17: what the finding panel says about numbers it cannot vouch for. A certified margin whose record does not support it
 * (review rc1, W3) is withheld with the reason; the pose row names the event it belongs to (QA, D4: it stood under the
 * limiting pair with the first failure's pose); reasons name their pairs; the banner does not claim that files changed.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { EvidenceDoc } from "../../contract";
import { useStore } from "../../store";
import { poseOwner } from "../../store/logic";
import type { StaleInfo } from "../../store/store";
import { doc, LID, model, motion, PLUG, oneRow } from "../../test/motionFixture";
import { FindingsPanel } from "./FindingsPanel";

vi.mock("../../store/store", async (importOriginal) => {
  const m = await importOriginal<typeof import("../../store/store")>();
  const now = (select?: (s: unknown) => unknown) => (select ? select(m.useStore.getState()) : m.useStore.getState());
  return { ...m, useStore: Object.assign(now, m.useStore) };
});
const blank = useStore.getState();
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

function html(d: EvidenceDoc, stale?: Partial<StaleInfo>): string {
  useStore.setState({
    docs: [d],
    activeDocPath: d.source.path,
    activeFindingId: d.findings[0].id,
    activeMotionId: d.motions[0].id,
    stale: stale ? { [d.source.path]: stale as StaleInfo } : {},
    model: { key: "k", files: ["/work/a.step"], info: model(["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:housing"]), meshes: [] },
  });
  return renderToStaticMarkup(<FindingsPanel />);
}

function words(d: EvidenceDoc, stale?: Partial<StaleInfo>): string {
  return html(d, stale)
    .replace(/<[^>]*>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/&gt;/g, ">")
    .replace(/\s+/g, " ");
}

describe("certified margin", () => {
  it("is shown when the document gives it", () => {
    const d = doc(motion({ first: null }));
    d.findings[0].margin = { ...d.findings[0].margin!, proved_mm: 0.075 };
    expect(words(d)).toMatch(/certified margin ≥ \+?0\.075/);
  });
  it("is withheld with the reason, and no number is given", () => {
    const d = doc(motion({ first: null }));
    d.findings[0].margin = { ...d.findings[0].margin!, proved_withheld: "the result lists 1 of the 2 pairs it checked" };
    const w = words(d);
    expect(w).toContain("certified margin withheld the result lists 1 of the 2 pairs it checked");
    expect(w).not.toContain("certified margin ≥");
  });
  it("says where it holds, when that is not the whole stroke (lane reh, F3)", () => {
    const d = doc(motion({ first: null }));
    const where = "from 0.5 mm on; before that the parts leave their seat";
    d.findings[0].margin = { ...d.findings[0].margin!, proved_mm: 0.3, proved_where: where };
    expect(words(d)).toMatch(/certified margin ≥ \+0\.300 mm \(from 0\.5 mm on; before that the parts leave their seat\)/);
  });
});

it("a value of which the second run found a closer one is at most that (Phase 17)", () => {
  const d = doc(motion({ first: null }));
  d.findings[0] = oneRow(d.findings[0], { value_mm: 2.5, margin_mm: 1.5, upper_bound: true, searched: true });
  expect(words(d)).toMatch(/at most 2\.500 mm.* remaining, at most \+1\.500 mm/);
});

it("a value that the second run could not prove says so, once (lane reh, R3)", () => {
  const d = doc(motion({ first: null }));
  const note = "the second run could not decide this check: distance query failed for sheet / block";
  d.findings[0] = oneRow(d.findings[0], { value_mm: 2.5, margin_mm: -0.5, upper_bound: true, searched: true, searched_note: note });
  expect(words(d)).toMatch(/at most 2\.500 mm the second run could not decide this check: distance query failed for sheet \/ block remaining, at most/);
  d.findings[0].margin = { ...d.findings[0].margin!, proved_withheld: note };
  expect(words(d).split(note).length).toBe(2);
});

it("a suggested correction whose record does not say how far its amount goes says so, and that nobody tried it (lane reh, F9; critic's second look, B)", () => {
  const d = doc(motion({ first: null }));
  Object.assign(d.findings[0], { change: { text: "open that gap by 0.150 mm" }, band_mm: 0.005 });
  const w = words(d);
  expect(w).toMatch(/open that gap by 0\.150 mm\s+Whether such an amount is enough for a PASS is not recorded\.\s+Nobody has tried this suggestion: check the revised part/);
  expect(w).not.toMatch(/only just reaches|amount is enough for a PASS(?! is not recorded)/);
});

it("an amount that is enough for a PASS is told in the server's words; the checker's smaller one stands only in the evidence", () => {
  const d = doc(motion({ first: null }));
  const text = "The face of boss has to give way by at least 0.630 mm toward +Z for a PASS: 0.300 mm into the path, 0.300 mm required, 0.030 mm so that it can be proven between the measured positions. This is enough if the face is flat and at right angles to Z.";
  const c = { item: "@1:plug | @1:boss", pair: ["@1:plug", "@1:boss"], text, amount_mm: 0.63, contains: { overlap_mm: 0.3, missing_mm: null, required_mm: 0.3, band_mm: 0.005, proof_mm: 0.025, tilt_mm: null }, checker_mm: 0.6, checker_text: "move that face by at least 0.600 mm toward +Z", requirement_mm: 0.3, margin_mm: -0.6 };
  const say = (o: object, kind?: string) => { Object.assign(d.findings[0], { changes: [{ ...c, ...o }], ...(kind ? { kind } : {}) }); const w = words(d); return { help: w.slice(w.indexOf("What would help"), w.indexOf("Nobody has tried")), rest: w.slice(w.indexOf("The checker's own suggestion")) }; };
  expect(say({}).help).toContain(text);
  expect(say({}).help).not.toMatch(/0\.600|needs more|only just/);
  expect(say({}).rest).toContain("0.600 mm");
  // the parts do not add up to the amount, or are not told: it is not taken for enough
  for (const o of [{ amount_mm: 0.7 }, { contains: null }, { amount_mm: null }]) expect(say(o).help).toContain("only just reaches the minimum, and a PASS needs more");
  // a shift that aligns two holes is no minimum of a gap
  expect(say({ amount_mm: null, contains: null, text: "shift the board by 0.4 mm" }, "pcb_mounting").help).not.toMatch(/minimum/);
});

it("a withheld tolerance margin is explained beside the nominal one, too", () => {
  const d = doc(motion({ first: null }));
  const f = d.findings[0];
  f.aspect = "nominal";
  const t = { margin_mm: 0.1, proved_withheld: "this file is not, unchanged, what a run of this Workbench wrote", json_path: "t" };
  d.findings.push({ ...f, id: "t", aspect: "tolerance", margin: t });
  expect(words(d)).toContain("tolerance margin withheld this file is not, unchanged, what a run of this Workbench wrote");
});

describe("pose row", () => {
  it("names the first failure and its pair, also under the limiting pair's margin", () => {
    const d = doc();
    d.findings[0].at = { param: "s", value: 1.78, unit: "mm", kind: "first_failure", bracket: [1.77, 1.78] };
    expect(words(d)).toMatch(/Pose first failure s = 1\.780 mm between 1\.769 mm and 1\.781 mm plug \/ boss/);
  });
  it("names the closest pose and its pair", () => {
    const d = doc(motion({ first: null }));
    d.findings[0].at = { param: "s", value: 10, unit: "mm", kind: "limiting" };
    expect(words(d)).toMatch(/Pose closest pose s = 10\.000 mm lid \/ boss/);
  });
  it("never lends one event's pair to another", () => {
    const m = motion();
    const f = doc(m).findings[0];
    const name = (k: string) => k.replace(/^@1:/, "");
    expect(poseOwner({ ...f, at: { ...f.at!, kind: "first_failure" } }, m, name)).toEqual({ event: "first failure", pair: PLUG.map(name).join(" / ") });
    expect(poseOwner({ ...f, at: { ...f.at!, kind: "limiting" } }, m, name)).toEqual({ event: "closest pose", pair: LID.map(name).join(" / ") });
    expect(poseOwner({ ...f, at: { ...f.at!, kind: "first_unproved" } }, m, name)).toEqual({ event: "first unproved", pair: null });
    expect(poseOwner({ ...f, at: { ...f.at!, kind: undefined } }, m, name)).toEqual({ event: "recorded pose", pair: null });
    const p = { ...f, aspect: "procedure", margin: { ...f.margin!, pair: PLUG }, at: { ...f.at!, kind: "first_blocked" } };
    expect(poseOwner(p, m, name)).toEqual({ event: "first blocked", pair: "plug / boss" });
  });
});

it("two reasons of two pairs can be told apart", () => {
  const d = doc();
  const r = { code: "below_minimum", status: "FAIL", message: "clearance below 0.3 mm over 1 travel interval(s)", json_path: "r" };
  d.findings[0].reasons = [{ ...r, moving: "@1:plug", obstacle: "@1:boss" }, { ...r, moving: "@1:lid", obstacle: "@1:boss" }];
  const w = words(d);
  expect(w).toContain("FAIL plug / boss clearance below");
  expect(w).toContain("FAIL lid / boss clearance below");
});

it("the banner gives the reasons and does not add one of its own", () => {
  const w = words(doc(), { stale: true, reasons: ["the check behind r.json did not see everything in its files: a.step holds geometry that the importer does not read"] });
  expect(w).toContain("STALE. These verdicts are not a current verification of this project: the check behind r.json did not see everything");
  expect(w).not.toContain("on disk");
});

it("says beside every number it calls proven that the record is rounded (review rc2, W-P)", () => {
  const d = doc(motion({ first: null }));
  d.precision = { step_mm: 1e-6, note: "The checker records 6 decimals." };
  const bound = { distance_mm: 0.625, pair: LID, json_path: "r.pairs[2]" };
  d.findings[0].margin = { ...d.findings[0].margin!, proved_mm: 0.125, pair_bound: bound };
  const page = html(d);
  for (const row of ["certified margin ≥", "proven distance ≥"]) expect(page).toContain(row);
  expect(page.split("The checker records 6 decimals.").length - 1).toBe(2);
});
