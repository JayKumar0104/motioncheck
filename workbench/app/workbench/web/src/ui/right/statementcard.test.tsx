/** What stands on the page for a board on its mounts (rc4; browser review of rc3, B2), rendered whole: list, card, sentence, technical evidence and comparison. The page of rc3 said of the board
 * that passes "pcb and case are 0.350 mm apart; 0.100 mm is needed", "Actual no gap left", "Missing 0.100 mm", and of the one whose seating gap is too large "To spare 0.200 mm". */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { EvidenceDoc, Finding, Measurement, Statement } from "../../contract";
import { useStore } from "../../store";
import { homeEvent, initialMotionValue } from "../../store/logic";
import { doc, LID, model, motion } from "../../test/motionFixture";
import real from "../../test/statements.json";
import { plainComparison } from "../../workflow/compared";
import { CompareDock } from "../dock/CompareDock";
import { useCheckRows } from "../left/Browser";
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
const plain = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/&#x27;/g, "'").replace(/\s+/g, " ").trim();

const KEYS = ["@1:pcb", "@1:case"];
type Key = "board_ok" | "board_shift" | "board_high";
/** the result as the server gives it; its margin block is the one of rc3, with the room's numbers and both parts */
function board(key: Key): EvidenceDoc {
  const d = doc(motion({ first: null })), f = { id: "requirement:mounts", requirement_id: "mounts", kind: "pcb_mounting", verdict: real[key].verdict, aspect: "nominal", headline: "mounts", parts: KEYS, faces: [], reasons: [], json_path: "requirements[0]",
    margin: { value_mm: 0.35, requirement_mm: 0.1, margin_mm: 0.25, pair: KEYS, kind: "evaluated", label: "pcb / case", json_path: "x" }, where: { xyz_mm: [0, 0, 0], json_path: "x" }, statements: real[key].statements } as unknown as Finding;
  return { ...d, findings: [f], motions: [], verdict: { overall: f.verdict, nominal: f.verdict } } as unknown as EvidenceDoc;
}
const near = { distance_mm: 0, exact: true, overlap: false, a: { solid: KEYS[0] }, b: { solid: KEYS[1] }, point_a_mm: [0, 0, 0], point_b_mm: [0, 0, 0] } as unknown as Measurement;
/** `measured`: a distance of the two parts is on screen, as in rc3 */
function shown(key: Key, measured = false): string {
  const d = board(key);
  useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: d.findings[0].id, activeMotionId: null, stale: {}, model: { key: "k", files: ["/work/a.step"], info: model(KEYS), meshes: [] },
    ...(measured ? { measurement: near, poseMeasure: { status: "done", value: 0, motionId: "", pair: KEYS as [string, string], measurement: near } } : {}) });
  return plain(renderToStaticMarkup(<FindingsPanel />));
}

describe("a board on its mounts, on the page", () => {
  it("passes: the room of the screw, what is needed of it and what is left", () => {
    const w = shown("board_ok");
    expect(w).toContain("Room for the screw in its hole hole at (−15.00, 0.00) Actual 0.350 mm Required at least 0.100 mm To spare 0.250 mm Recorded by the checker");
    expect(w).toContain("Hole at (−15.00, 0.00), room for the screw in its hole: 0.350 mm; at least 0.100 mm is needed.");
  });
  it("fails for the gap under the board: too much of it, and nothing to spare", () => {
    const w = shown("board_high");
    expect(w).toContain("Gap between the board and its mount hole at (−15.00, 0.00) Actual 0.300 mm Required at most 0.100 mm Too much 0.200 mm");
    expect(w).toContain("Not met, too: Hole at (15.00, 0.00), gap between the board and its mount: 0.300 mm; at most 0.100 mm is allowed");
    expect(w).not.toMatch(/To spare/);
    expect(w).toContain("−0.200 mm"); // in the list
  });
  it("fails for the offset", () => {
    const w = shown("board_shift");
    expect(w).toContain("Actual −0.250 mm Required at least 0.100 mm Missing 0.350 mm");
    expect(w).toContain("offset of the mount from the hole: 0.600 mm; at most 0.250 mm is allowed");
  });
  it("says nothing about a gap between the two parts, also when a distance of them is on screen", () => {
    for (const key of ["board_ok", "board_high", "board_shift"] as const) for (const measured of [false, true]) {
      const w = shown(key, measured);
      expect(w, key).not.toMatch(/apart|\btouch|overlap|no gap left|measured now|measured 0|pcb to case|remaining/i);
    }
    expect(shown("board_ok")).not.toMatch(/missing|too much/i);
  });
  it("the evidence has every row by itself", () => {
    const w = shown("board_high"), rows = w.slice(w.indexOf("What was compared"));
    expect(rows.match(/Hole at \(−?15\.00, 0\.00\), [a-z ]+: /g)).toHaveLength(real.board_high.statements.length);
    expect(rows).toContain("FAIL deciding Hole at (−15.00, 0.00), gap between the board and its mount: 0.300 mm; at most 0.100 mm is allowed");
    expect(rows).toContain("PASS Hole at (−15.00, 0.00), room for the screw in its hole: 0.350 mm; at least 0.100 mm is needed");
  });
});

it("a check without an answer says what to do next; one with an answer does not", () => {
  const show = (verdict: string) => {
    const d = board("board_ok"), f = { ...d.findings[0], verdict, statements: [], reasons: [{ code: "near_threshold", status: verdict, message: "the gap lies within the band" }], next_steps: ["Ask for 0.010 mm less, or make the gap larger."] } as unknown as Finding;
    useStore.setState({ docs: [{ ...d, findings: [f] }], activeDocPath: d.source.path, activeFindingId: f.id, activeMotionId: null, stale: {} });
    return plain(renderToStaticMarkup(<FindingsPanel />));
  };
  expect(show("INCONCLUSIVE")).toContain("What you can do Ask for 0.010 mm less, or make the gap larger.");
  expect(show("FAIL")).not.toContain("What you can do");
});

describe("two results side by side, on the page", () => {
  const S = (o: Partial<Statement>) => ({ row: "r", role: "deciding", status: "FAIL", quantity: "gap", says: "gap", between: LID, of: null, value: 0.3, unit: "mm", limit: 0.5, sense: "min", difference: 0.2, side: "missing", at: null, point_mm: null, ...o });
  const compare = (row: object, o: object = {}) => {
    const d = board("board_ok");
    const comparison = plainComparison({ before: { file: "/w/a.json" }, after: { file: "/w/b.json" }, same_project: true, same_requirements: true, parts: [], ...o,
      rows: [{ id: "mounts", kind: "clearance", presence: "both", parts: [], definition_changed: false, overall: { before: "PASS", after: "FAIL" }, ...row }] } as never);
    const c = { ...d, comparison } as unknown as EvidenceDoc;
    useStore.setState({ docs: [c], activeDocPath: c.source.path, stale: {} });
    return plain(renderToStaticMarkup(<CompareDock />));
  };
  it("a board: each side by what decided there, no pair of parts and no difference of two quantities", () => {
    const w = compare({ kind: "pcb_mounting", margin: { nominal: { before: 0.25, after: 0.25, item_before: "hole:1", item_after: "hole:1" } }, margin_delta_mm: 0.4, statements: { before: real.board_ok.statements[0], after: real.board_high.statements[0] },
      pairs: [{ item: "hole:1", pair: KEYS, requirement_mm: 0.1, before: { value_mm: 0.35, margin_mm: 0.25, status: "PASS" }, after: { value_mm: 0.35, margin_mm: 0.25, status: "FAIL" }, roles: ["fails_now", "limiting_before", "limiting_after"] }] });
    expect(w).toContain("Room for the screw in its hole, hole at (−15.00, 0.00): 0.350 mm, at least 0.100 mm");
    expect(w).toContain("Gap between the board and its mount, hole at (−15.00, 0.00): 0.300 mm, at most 0.100 mm");
    expect(w).not.toMatch(/to spare|smallest gap|0\.400|0\.250/i);
  });
  it("a changed requirement: both values, and no difference (B12)", () => {
    const w = compare({ definition_changed: true, overall: { before: "FAIL", after: "PASS" }, margin_delta_mm: 0.4, margin: { nominal: { before: -0.2, after: 0.2, item_before: LID.join(" | "), item_after: LID.join(" | ") } },
      statements: { before: S({}), after: S({ status: "PASS", limit: 0.1, difference: 0.2, side: "spare" }) } }, { same_requirements: false });
    expect(w).toContain("0.500 mm before, 0.100 mm after");
    expect(w).toContain("0.200 mm missing");
    expect(w).toContain("0.200 mm to spare");
    expect(w).not.toContain("0.400");
  });
  it("a sentence of the file that credits a repair does not come in with a statement", () => {
    const w = compare({ statements: { before: S({ says: "confirmed repair" }), after: S({ scenario: "proven fix" }) } });
    expect(w).not.toMatch(/confirmed repair|proven fix/i);
    expect(w).not.toMatch(/\d\.\d{3} mm/); // the whole statement goes, not only its words
  });
});

/** Independent test set C on rc3: what stands in the first place beside a FAIL. */
describe("a finding opens on the row that decides", () => {
  const S = (o: object) => ({ row: "r", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: null, of: null, value: null, unit: "mm", limit: null, sense: "min", difference: null, side: null, at: null, point_mm: null, ...o });
  const PP = ["@1:plug", "@1:lid"], PR = ["@1:plug", "@1:boss"]; // names of the fixture's model
  const open = (f: object, m: object | null, others: object[] = []) => {
    const base = doc(motion()), g = { ...base.findings[0], where: undefined, margin: undefined, changes: undefined, ...f, motion_id: m ? "m" : undefined } as unknown as Finding;
    const w = m ? ({ ...base.motions[0], id: "m", finding_id: g.id, pairs: undefined, curve: undefined, floor: undefined, tracks: { sampled: [], certified: [] }, first_failure: undefined, ...m } as never as ReturnType<typeof motion>) : null;
    const d = { ...base, findings: [g, ...others], motions: w ? [w] : [] } as unknown as EvidenceDoc, home = w ? homeEvent(g, w) : null;
    useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: g.id, activeMotionId: w?.id ?? null, motionValue: w ? initialMotionValue(w, g) : 0, motionEvent: home?.kind ?? null, stale: {}, measurement: null, poseMeasure: null,
      model: { key: "k", files: ["/work/a.step"], info: model(["@1:plug", "@1:lid", "@1:boss"]), meshes: [] } });
    return plain(renderToStaticMarkup(<FindingsPanel />)).split("Technical evidence")[0];
  };
  const panel = S({ between: PP, value: 0.8, limit: 0.5, difference: 0.3, side: "spare", overlap: false, at: { param: "s", value: 4, unit: "mm" } });
  const marks = { worst: { value: 4, pair: PP, distance_mm: 0.8, overlap: false }, limiting: { value: 4, pair: PP, overlap: false } };
  it("a plug that runs into its socket: the overlap, not the gap to the panel", () => {
    const w = open({ verdict: "FAIL", kind: "usb_mating", statements: [panel, S({ role: "first", status: "FAIL", between: PR, overlap: true, limit: 0, at: { param: "s", value: 13.5, unit: "mm" } })] },
      { ...marks, first_failure: { value: 13.5, pair: PR, kind: "interference" }, tracks: { sampled: [], certified: [{ kind: "interference", lo: 13.5, hi: 20, pair: PR, requirement_mm: 0 }] } });
    expect(w).toContain("plug to boss Actual overlap Required no overlap");
    expect(w).toContain("plug runs into boss at 13.50 mm");
    expect(w).toContain("Smallest gap elsewhere at 4.00 mm");
    expect(w).not.toMatch(/0\.800|to spare/i);
  });
  it("what decides without a position stands first; beside its FAIL no gap that passes is shown", () => {
    const room = S({ status: "FAIL", quantity: "plug_room", says: "room of the plug in its receptacle", of: "plug / boss", value: -0.1, limit: 0, difference: 0.1, side: "missing" });
    const w = open({ verdict: "FAIL", kind: "usb_mating", reasons: [], statements: [room, { ...panel, role: "other" }] }, marks);
    expect(w).toContain("Room of the plug in its receptacle plug / boss Actual −0.100 mm Required at least 0.000 mm Missing 0.100 mm");
    expect(w).not.toMatch(/0\.800|to spare/i);
    const ok = open({ verdict: "PASS", kind: "usb_mating", reasons: [], statements: [{ ...room, status: "PASS", value: 0.2, difference: 0.2, side: "spare" }, { ...panel, role: "other" }] }, marks);
    expect(ok).toMatch(/Room of the plug in its receptacle.*Actual 0\.200 mm.*plug to lid Actual 0\.800 mm Required 0\.500 mm To spare 0\.300 mm/); // a PASS shows both
  });
  it("a check that fails with its tolerances is a FAIL in the list, and its drawn half says so before any number", () => {
    const AB = ["@1:plug", "@1:lid"], id = { requirement_id: "to1", kind: "clearance", procedure: undefined, operation: undefined, reasons: [] };
    const drawn = { ...id, id: "requirement:to1:nominal", aspect: "nominal", verdict: "PASS", statements: [S({ between: AB, value: 0.7, limit: 0.5, difference: 0.2, side: "spare" })] };
    const bad = { ...doc(motion()).findings[0], ...id, id: "requirement:to1:tolerance", aspect: "tolerance", verdict: "FAIL", margin: undefined, motion_id: undefined, statements: [S({ status: "FAIL", between: AB, value: 0.45, limit: 0.5, difference: 0.05, side: "missing", scenario: "tolerance case: t_a (x +0.250 mm)" })] };
    const w = open(drawn, null, [bad]);
    expect(w).toMatch(/As drawn: meets the limit a\.step to1 /); // its own head: no FAIL of the whole stands over numbers that pass, and no PASS either
    expect(w.split("All results")[0]).not.toMatch(/\bFAIL\b|0\.450/);
    const halves = w.indexOf("as drawn: meets the limit ; with tolerances: does not meet the limit");
    expect(halves).toBeGreaterThan(0);
    expect(halves).toBeLessThan(w.indexOf("0.700 mm"));
    expect(w).not.toMatch(/\bPASS\b/);
    const all = plain(renderToStaticMarkup(<FindingsPanel />)), list = all.slice(all.indexOf("All results"));
    expect(list).toMatch(/^All results \(1\)/);
    expect(list).not.toMatch(/PASS \d|PASS as recorded/); // "why not PASS" is the name of a filter
    const t = open(bad, null, [{ ...doc(motion()).findings[0], ...drawn, margin: undefined, motion_id: undefined }]);
    expect(t).toContain("Actual 0.450 mm Required 0.500 mm Missing 0.050 mm Recorded by the checker for this tolerance case: t_a (x +0.250 mm). The parts are drawn without it");
  });
  it("in the tree the check has the verdict, and its halves stand below it in words", () => {
    const AB = ["@1:plug", "@1:lid"], id = { requirement_id: "to1", kind: "clearance", procedure: undefined, operation: undefined, reasons: [], motion_id: undefined, margin: undefined };
    const drawn = { ...doc(motion()).findings[0], ...id, id: "requirement:to1:nominal", aspect: "nominal", verdict: "PASS", statements: [S({ between: AB, value: 0.7, limit: 0.5, difference: 0.2, side: "spare" })] };
    open(drawn, null, [{ ...drawn, id: "requirement:to1:tolerance", aspect: "tolerance", verdict: "FAIL", statements: [] }]);
    let rows: ReturnType<typeof useCheckRows>["rows"] = [];
    const Probe = () => ((rows = useCheckRows(null).rows), null);
    renderToStaticMarkup(<Probe />);
    expect(rows.map((r) => [r.label, r.half ? null : r.finding?.verdict, r.depth])).toEqual([["to1", "FAIL", 0], ["as drawn: meets the limit", null, 1], ["with tolerances: does not meet the limit", null, 1]]);
  });
});

/** Package review of rc4, W1 (cover.toml): two lift-offs that leave the beam out. Both pass, and the beam would be hit. */
describe("what a check did not look at", () => {
  const K = ["@1:lid", "@1:boss", "@1:tray", "@1:plug"]; // of the fixture's model: the lid moves, the plug is the beam
  const base = doc(motion({ first: null })), cover = { against: ["@1:boss", "@1:tray"], left_out: [{ solid: "@1:plug", why: "excluded" }] };
  const put = (coverage: unknown, active: boolean) => {
    const fs = ["only_lip", "but_beam"].map((id) => ({ ...base.findings[0], id: "operation:p/" + id, requirement_id: "p/" + id, procedure: "p", operation: id, kind: "lift_off", verdict: "PASS", coverage }) as unknown as Finding), d = { ...base, findings: fs, verdict: { overall: "PASS" } } as unknown as EvidenceDoc;
    useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: active ? fs[0].id : null, activeMotionId: null, stale: {}, model: { key: "k", files: ["/work/a.step"], info: model(K), meshes: [] } });
    return plain(renderToStaticMarkup(<FindingsPanel />));
  };
  it("the page of the finding names it before any number", () => {
    const w = put(cover, true);
    expect(w).toContain("Against boss and tray. Not checked: plug, left out in the check.");
    expect(w.indexOf("Not checked: plug")).toBeLessThan(w.indexOf("Actual"));
    expect(put(undefined, true)).toContain("Which parts this check looked at is not recorded.");
    expect(put({ against: K.slice(1), left_out: [] }, true)).not.toContain("Not checked");
  });
  it("the note under a result in which everything passed names it, too", () => {
    expect(put(cover, false)).toContain("This covers these 2 checks and nothing else. Not checked: plug in only_lip and but_beam. It is no approval");
    expect(put({ ...cover, left_out: [] }, false)).not.toContain("Not checked");
  });
  it("and so does a comparison of two results that did not look at the same parts", () => {
    const comparison = plainComparison({ before: { file: "/w/a.json" }, after: { file: "/w/b.json" }, same_project: true, same_requirements: true, parts: [],
      rows: [{ id: "p/but_beam", kind: "lift_off", presence: "both", parts: [], definition_changed: false, overall: { before: "FAIL", after: "PASS" }, coverage: { before: { against: K.slice(1), left_out: [] }, after: cover } }] } as never);
    const c = { ...base, comparison } as unknown as EvidenceDoc;
    useStore.setState({ docs: [c], activeDocPath: c.source.path, stale: {} });
    expect(plain(renderToStaticMarkup(<CompareDock />))).toContain("The two results did not look at the same parts. Before: Against boss, tray and plug. After: Against boss and tray. Not checked: plug, left out in the check.");
  });
});

/** Walk `cards` on the frozen rc4: "To spare 0.200" beside INCONCLUSIVE. */
it("beside a verdict that is no answer nothing is to spare and nothing is missing, on the whole page", () => {
  const base = doc(motion({ first: null }));
  for (const verdict of ["INCONCLUSIVE", "ERROR", "NOT_RUN", "UNDECIDED"]) {
    const row = { row: "r", role: "deciding", status: "PASS", quantity: "gap", says: "gap", between: LID, of: null, value: 0.4, unit: "mm", limit: 0.2, sense: "min", difference: 0.2, side: "spare", at: null, point_mm: null };
    const f = { ...base.findings[0], verdict, kind: "clearance", motion_id: undefined, statements: [row], margin: { value_mm: 0.4, requirement_mm: 0.2, margin_mm: 0.2, pair: LID, kind: "evaluated" }, reasons: [{ code: "not_proven", status: "INCONCLUSIVE", message: "it is not proven" }] } as unknown as Finding, d = { ...base, findings: [f], motions: [] } as unknown as EvidenceDoc;
    useStore.setState({ docs: [d], activeDocPath: d.source.path, activeFindingId: f.id, activeMotionId: null, stale: {}, model: { key: "k", files: ["/work/a.step"], info: model(LID), meshes: [] } });
    const w = plain(renderToStaticMarkup(<FindingsPanel />));
    expect(w, verdict).toContain("Actual 0.400 mm Required 0.200 mm This was measured; it is no answer.");
    expect(w, verdict).toContain("0.400 mm, no answer");
    expect(w.replace(/why not PASS|That is not a pass/g, ""), verdict).not.toMatch(/to spare|missing|remaining|[+]0\.200|\bPASS\b/i);
  }
});

