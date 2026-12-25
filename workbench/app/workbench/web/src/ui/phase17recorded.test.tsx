/** Phase 17 (contract P8, ledger W4 and W7): a verdict that is not confirmed current is neutral and says "as recorded". */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { EvidenceDoc, Health, Job } from "../contract";
import { useStore } from "../store";
import type { StaleInfo } from "../store/store";
import { doc, model, motion } from "../test/motionFixture";
import { FindingsPanel } from "./right/FindingsPanel";
import { MotionHeader } from "./dock/MotionDock";
import { JobsDock } from "./dock/JobsDock";
import { TopBar } from "./shell/TopBar";
import { Browser } from "./left/Browser";
import { NextStep } from "./right/NextStep";

vi.mock("../store/store", async (importOriginal) => {
  const m = await importOriginal<typeof import("../store/store")>();
  const now = (select?: (s: unknown) => unknown) => (select ? select(m.useStore.getState()) : m.useStore.getState());
  return { ...m, useStore: Object.assign(now, m.useStore) };
});
const blank = useStore.getState();
beforeEach(() => void vi.spyOn(console, "error").mockImplementation(() => undefined));
afterEach(() => {
  useStore.setState(blank, true);
  vi.restoreAllMocks();
});

const claim = (status: string, age = 0): StaleInfo =>
  ({
    stale: status === "stale",
    reasons: ["test"],
    assessment: { status, jobId: "j1", reasons: ["test"] },
    checkedAt: Date.now() - age,
    ...(status === "imported" ? { provenance: { status: "imported", why: "not written by a run of this Workbench" } } : {}),
  }) as unknown as StaleInfo;

const job = (d: EvidenceDoc): Job =>
  ({ id: "j1", kind: "project_check", argv: ["check"], cwd: "/work", started_at: 1, finished_at: 2, state: "done", exit_code: 1, verdict: d.verdict.overall,
    outputs: { result: d.source.path }, log_tail: "", request: { kind: "project_check", project: "/work/a.toml" } }) as unknown as Job;

function show(d: EvidenceDoc, st: StaleInfo | undefined, connection: "ok" | "lost" = "ok"): void {
  useStore.setState({
    docs: [d],
    activeDocPath: d.source.path,
    activeFindingId: d.findings[0].id,
    activeMotionId: d.motions[0].id,
    connection,
    stale: st ? { [d.source.path]: st } : {},
    jobs: [job(d)],
    selectedJobId: "j1",
    model: { key: "k", files: ["/work/a.step"], info: model(["@1:plug", "@1:lid", "@1:tray", "@1:boss", "@1:housing"]), meshes: [] },
  });
}
const VIEWS: [string, () => ReactElement][] = [
  ["top bar", () => <TopBar />],
  ["findings and detail", () => <FindingsPanel />],
  // Phase 19: the movement panel repeats no verdict any more (see below); the tree and the next step show it
  ["checks in the tree", () => <Browser />],
  ["next step", () => <NextStep />],
  ["jobs", () => <JobsDock />],
];
/** Every verdict badge: its class and its words. */
const badges = (html: string) =>
  [...html.matchAll(/<span class="mc-verdict ([^"]*)"[^>]*>(.*?)<\/span><\/span>|<span class="mc-verdict ([^"]*)"[^>]*>(.*?)<\/span>/gs)].map((m) => ({
    cls: m[1] ?? m[3],
    text: (m[0] ?? "").replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim(),
  }));
const COLOURED = /mc-verdict--(pass|fail|inconclusive|error)\b/;

const STATES: [string, StaleInfo | undefined, "ok" | "lost"][] = [
  ["imported", claim("imported"), "ok"],
  ["stale", claim("stale"), "ok"],
  ["missing", claim("missing"), "ok"],
  ["superseded by a newer run", claim("superseded"), "ok"],
  ["unavailable (viewer-only)", claim("unavailable"), "ok"],
  ["not answered yet", undefined, "ok"],
  ["current, but not re-confirmed for a minute", claim("current", 60_000), "ok"],
  ["current, but the connection is lost", claim("current"), "lost"],
];

describe.each([["FAIL", doc()], ["PASS", doc(motion({ first: null }))]] as [string, EvidenceDoc][])("a recorded %s", (_v, d) => {
  describe.each(STATES)("%s", (_name, st, connection) => {
    it.each(VIEWS)("%s: neutral, and worded", (_view, el) => {
      show(d, st, connection);
      const html = renderToStaticMarkup(el());
      const all = badges(html);
      expect(all.length).toBeGreaterThan(0);
      expect(all.filter((b) => COLOURED.test(b.cls))).toEqual([]);
      expect(html.toLowerCase()).toContain("as recorded");
    });
  });
  it.each(VIEWS)("%s: a verdict confirmed current keeps its colour and has no such words", (_view, el) => {
    show(d, claim("current"));
    const html = renderToStaticMarkup(el());
    expect(badges(html).some((b) => COLOURED.test(b.cls))).toBe(true);
    expect(badges(html).some((b) => /as recorded/i.test(b.text))).toBe(false);
  });
});

it("a job's ERROR is its own outcome and stays an error", () => {
  const d = doc();
  show(d, claim("stale"));
  useStore.setState({ jobs: [{ ...job(d), verdict: "ERROR", error_reason: "unreadable input" }] });
  expect(badges(renderToStaticMarkup(<JobsDock />)).some((b) => b.cls.includes("mc-verdict--error"))).toBe(true);
});

it("the movement panel tells no verdict, so none can be out of date there", () => {
  const d = doc();
  show(d, claim("current"));
  expect(badges(renderToStaticMarkup(<MotionHeader />))).toEqual([]);
});

// Phase 19: the numbered boxes of the Guide ("5 check ready / unavailable") are gone. What they protected holds for what starts a run now.
describe("starting a run", () => {
  const health = (mode: string) => ({ mode, viewer_only: { reason: "no result channel" } }) as unknown as Health;
  const project = { path: "/work/a.toml", name: "a", inputs: [], requirements: [{ id: "gap", kind: "clearance" }], procedures: [] } as never;
  /** The buttons that run the checks: their words and whether they can be pressed. */
  const runs = (html: string) =>
    [...html.matchAll(/<button([^>]*)>(.*?)<\/button>/gs)]
      .map((b) => ({ off: b[1].includes('aria-disabled="true"'), why: /data-tip="([^"]*)"/.exec(b[1])?.[1] ?? "", text: b[2].replace(/<[^>]*>/g, "").trim() }))
      .filter((b) => /^Run \d* ?checks?/.test(b.text));
  it.each([["top bar", () => <TopBar />], ["next step", () => <NextStep />]] as [string, () => ReactElement][])("%s: viewer-only never offers it, and says why; else it is offered", (_n, el) => {
    useStore.setState({ health: health("viewer_only"), project });
    let r = runs(renderToStaticMarkup(el()));
    expect(r.length).toBe(1);
    expect(r[0].off).toBe(true);
    expect(r[0].why).toContain("no result channel");
    useStore.setState({ health: health("full") });
    r = runs(renderToStaticMarkup(el()));
    expect([r.length, r[0].off]).toEqual([1, false]);
  });
  it("not while the server does not answer", () => {
    useStore.setState({ health: health("full"), project, connection: "lost" });
    expect(runs(renderToStaticMarkup(<TopBar />))[0].off).toBe(true);
  });
});
