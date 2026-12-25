/** Phase 17 (contract P1-P5): what the clearance plot draws and says belongs to the result's limiting pair. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { EvidenceDoc, Motion } from "../../contract";
import { MotionChart } from "./MotionChart";
import * as chart from "./chartData";
import { useStore } from "../../store";
// Phase 19: the plot has new names (tightest pair, first violation, guaranteed at least, stretches), larger points, and open squares for the pair of the
// first violation. The reader below knows them; every statement that these tests protect is unchanged.
import { asRc3, bound, doc, FLOOR, LID, LID_PROFILE, LIMIT, model, motion, PLUG, PLUG_PROFILE, type Pt } from "../../test/motionFixture";

// static rendering reads the initial store; give the components the current one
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

const GREEN = "#2f8f63";
const BRIGHT = "#cfd6de";

interface Drawn {
  html: string;
  words: string;
  /** The certified line, read back through the axis labels. */
  bound: Pt[];
  /** The bright dots: what the plot presents as the limiting pair's evaluated poses. */
  bright: Pt[];
  /** Every dot of every pair. */
  dots: Pt[];
  tips: string[];
}

const plain = (s: string) =>
  s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/&amp;/g, "&");

function draw(d: EvidenceDoc, labels: Record<string, string> = {}): Drawn {
  const m = d.motions[0];
  const keys = [...new Set([...m.moving, ...m.tracks.sampled.flatMap((s) => s.pair ?? [])])];
  useStore.setState({
    docs: [d],
    activeDocPath: d.source.path,
    activeFindingId: d.findings[0].id,
    activeMotionId: m.id,
    model: { key: "k", files: ["/work/a.step"], info: { ...model(keys, labels), files: model(["@1:x"]).files }, meshes: [] },
  });
  const html = renderToStaticMarkup(<MotionChart />);
  const plot = html.match(/<svg[^>]*class="mc-plot".*?<\/svg>/s)![0];
  const num = (s: string) => Number(s.replace("−", "-"));
  const axis = (ticks: Pt[]) => {
    const [a, b] = [ticks[0], ticks[ticks.length - 1]];
    return (p: number) => a[0] + ((p - a[1]) * (b[0] - a[0])) / (b[1] - a[1]);
  };
  const y = axis([...plot.matchAll(/<text x="[^"]*" y="([^"]*)" text-anchor="end" class="mc-plot__tick">([^<]*)</g)].map((t): Pt => [num(t[2]), num(t[1]) - 3.5]));
  const x = axis([...html.matchAll(/<text x="([^"]*)" y="15" text-anchor="middle" class="mc-plot__tick">([^<]*)</g)].map((t): Pt => [num(t[2]), num(t[1])]));
  const green = [...plot.matchAll(/<path[^>]*>/g)].map((p) => p[0]).filter((p) => p.includes(`stroke="${GREEN}"`) && p.includes('stroke-width="1.5"'));
  expect(green.length).toBeLessThanOrEqual(1);
  const circles = [...plot.matchAll(/<circle cx="([^"]*)" cy="([^"]*)" r="([^"]*)" fill="([^"]*)"/g)];
  const at = (c: RegExpMatchArray): Pt => [x(num(c[1])), y(num(c[2]))];
  const squares = [...plot.matchAll(/<rect x="([^"]*)" y="([^"]*)" width="5" height="5" fill="none"/g)].map((c): Pt => [x(num(c[1]) + 2.5), y(num(c[2]) + 2.5)]);
  return {
    html,
    words: plain(html.replace(/<title>.*?<\/title>/gs, " ").replace(/<[^>]*>/g, " ")).replace(/\s+/g, " "),
    bound: green.length ? [...green[0].matchAll(/[ML]([-\d.]+),([-\d.]+)/g)].map((q): Pt => [x(num(q[1])), y(num(q[2]))]) : [],
    bright: circles.filter((c) => c[3] === String(chart.DOT) && c[4] === BRIGHT).map(at),
    dots: [...circles.map(at), ...squares],
    tips: [...html.matchAll(/data-tip="([^"]*)"/g)].map((t) => plain(t[1])),
  };
}

/** Largest distance between the drawn line and a pair's own bound at the drawn vertices. */
function off(line: Pt[], profile: Pt[]): number {
  const own = bound(profile);
  const at = (s: number) => {
    const i = Math.max(1, own.findIndex((p) => p[0] >= s - 1e-9));
    const [[a, da], [b, db]] = [own[i - 1], own[i]];
    return b === a ? db : da + ((db - da) * (s - a)) / (b - a);
  };
  return Math.max(...line.map(([s, d]) => Math.abs(at(s) - d)));
}
const TOL = 0.05; // 0.1 px written at 80 px height
const near = (a: Pt, b: Pt) => Math.abs(a[0] - b[0]) < 0.02 && Math.abs(a[1] - b[1]) < TOL;

describe("the certified line and the bright dots", () => {
  it("are the limiting pair's when another pair failed first", () => {
    const d = draw(doc());
    expect(d.bound.length).toBeGreaterThan(5);
    expect(off(d.bound, LID_PROFILE)).toBeLessThan(TOL);
    expect(off(d.bound, PLUG_PROFILE)).toBeGreaterThan(0.5);
    const exact = LID_PROFILE.filter((p) => p[1] <= LIMIT);
    expect(d.bright.length).toBe(exact.length);
    for (const p of d.bright) expect(exact.some((q) => near(p, q))).toBe(true);
    expect(d.words).toContain("tightest pair: lid / boss");
    expect(d.words).toContain("first violation: plug / boss");
  });

  it("never present the first violation's pair as the limiting one in an rc3 document", () => {
    const d = draw(asRc3(doc()));
    expect(d.bound).toEqual([]);
    expect(d.bright.every((p) => LID_PROFILE.some((q) => near(p, q)))).toBe(true);
    expect(d.words).toContain("unavailable");
  });

  it("are drawn from an rc3 document when its one envelope is the limiting pair's", () => {
    const old = asRc3(doc(motion({ first: null })));
    old.motions[0].floor = { mm: FLOOR, json_path: "r.requirement_mm" }; // the scale follows the required line, and that comes from the movement's own record only (rc4)
    const d = draw(old);
    expect(off(d.bound, LID_PROFILE)).toBeLessThan(TOL);
    expect(d.words).toContain("tightest pair: lid / boss");
  });

  it("are the same when the first and the limiting pair are one", () => {
    const d = draw(doc(motion({ first: { pair: LID, profile: LID_PROFILE, at: 9.7 } })));
    expect(off(d.bound, LID_PROFILE)).toBeLessThan(TOL);
    expect(d.words).toContain("tightest pair: lid / boss");
    expect(d.words).not.toContain("first violation:");
  });

  it("do not depend on the order of the checker's rows or of the samples", () => {
    const a = draw(doc());
    const m = motion({ limitingRowFirst: true });
    m.tracks.sampled.reverse();
    const b = draw(doc(m));
    expect(b.bound).toEqual(a.bound);
    expect([...b.bright].sort((p, q) => p[0] - q[0])).toEqual([...a.bright].sort((p, q) => p[0] - q[0]));
  });

  it("stay one pair's where the curves cross and another pair is closer", () => {
    // at s = 2.4 the plug is closer (0.2) than the lid (upper bound only), at s = 12.5 the lid is (0)
    const d = draw(doc());
    const at = (s: number) => d.bound.reduce((b, p) => (Math.abs(p[0] - s) < Math.abs(b[0] - s) ? p : b));
    expect(at(12.5)[1]).toBeLessThan(TOL);
    expect(d.bound.filter((p) => p[0] > 2 && p[0] < 8 && p[1] < 0.25 && PLUG_PROFILE.some((q) => near(p, q)))).toEqual([]);
    const tip = d.tips.find((t) => /lower bound/.test(t))!;
    expect(tip).toContain("lid / boss only");
    expect(tip).toContain("nothing about the other 2 pairs");
  });
});

describe("a limiting pair without a curve", () => {
  const without = () => {
    const m = motion();
    m.curve = {
      role: "limiting",
      available: false,
      pair: LID,
      pair_id: m.curve!.pair_id,
      reason: { code: "no_profile", message: "the result records no evaluated poses for this pair" },
      json_path: "r.closest_approach",
    } as Motion["curve"];
    delete m.tracks.envelope;
    delete m.tracks.envelope_pair;
    m.tracks.sampled = m.tracks.sampled.filter((s) => s.pair!.join() !== LID.join());
    return doc(m);
  };
  it("is shown as unavailable, with the reason, and no other pair takes its place", () => {
    const d = draw(without());
    expect(d.bound).toEqual([]);
    expect(d.bright).toEqual([]);
    expect(d.words).toContain("tightest pair: lid / boss");
    expect(d.words).toContain("unavailable");
    expect(d.words).toContain("records no evaluated poses");
  });
  it("leaves the other pairs' evaluated poses on the plot, named as theirs", () => {
    const d = draw(without());
    expect(d.dots.length).toBeGreaterThan(0);
    expect(d.tips.some((t) => t.startsWith("plug / boss: pair of the first violation"))).toBe(true);
  });
});

describe("a file that is not an unaltered run of this Workbench", () => {
  const why = "this file is not, unchanged, what a run of this Workbench wrote";
  it("has its recorded poses and no certified line, and nothing it states is called certified", () => {
    const m = motion();
    const failed = { lo: 1.7, hi: 2.4, kind: "violation" as const, scope: "operation" as const, json_path: "v" };
    const whole = draw(doc({ ...m, tracks: { ...m.tracks, certified: [failed] } }));
    expect(whole.words).toContain("stretches: certified by the checker");
    expect(whole.tips.join("\n")).toContain("certified (from the result JSON): verified violation");
    const { envelope: _e, envelope_pair: _p, envelopes: _s, ...tracks } = m.tracks;
    const d = draw(
      doc({
        ...m,
        tracks: { ...tracks, certified: [failed] },
        curve: { ...m.curve!, available: false, envelope: undefined, bound_mm: undefined, reason: { code: "not_certified", message: why } },
        certificate: { complete: false, why: [why], foreign: true },
      }),
    );
    expect(d.bound).toEqual([]);
    expect(d.dots.length).toBeGreaterThan(5);
    expect(d.words).toContain(`guaranteed gap unavailable: ${why}`);
    expect(d.words).toContain("stretches: as recorded");
    expect(d.words).toContain("measured, as recorded");
    expect(d.words).not.toContain("guaranteed at least");
    expect(d.words).not.toMatch(/certified by|certified \(from/);
    const tips = d.tips.join("\n");
    expect(tips).toContain("(from the result JSON): violation, as recorded");
    expect(tips).toContain(`Nothing is certified: ${why}`);
    expect(tips).not.toMatch(/certified \(from|verified violation/);
    const passed = { ...m, tracks: { ...tracks, certified: [] }, certificate: { complete: false, why: [why], foreign: true } };
    expect(draw(doc(passed)).words).toContain("withheld (the reason is above the plot)");
    expect(draw(doc({ ...passed, certificate: undefined })).words).toContain("none stated in the result JSON");
  });
});

describe("full range", () => {
  it("holds every plotted value, those of the other pairs too", () => {
    const far: Pt[] = [[0, 1.2], [20, 1.25]];
    const m = motion({ first: null, limiting: { pair: LID, profile: [[0, 0.2], [10, 0.1], [20, 0.2]], at: 10, mm: 0.1 }, others: [{ pair: ["@1:tray", "@1:housing"], profile: far }] });
    const e = doc(m);
    delete m.floor; // without a floor the plot opens with the full range
    e.findings[0].margin!.requirement_mm = undefined;
    const d = draw(e);
    expect(d.tips.filter((t) => t.includes("clipped"))).toEqual([]);
    for (const p of far) expect(d.dots.some((q) => near(p, q))).toBe(true);
  });
});

describe("distances above what the checker measures exactly", () => {
  it("are not plotted as clearances", () => {
    const d = draw(doc());
    expect(d.dots.length).toBeGreaterThan(10);
    expect(Math.max(...d.dots.map((p) => p[1]))).toBeLessThan(LIMIT + TOL);
    expect(d.words).toContain("more than 1.305 mm");
  });
  it("leave the closest pair open when every recorded distance is one", () => {
    const m = motion({ first: null });
    m.curve = { ...m.curve!, established: false, message: "every recorded distance is an upper bound" };
    const d = draw(doc(m));
    expect(d.words).toContain("lowest recorded distance: lid / boss");
    expect(d.words).not.toContain("tightest pair:");
  });
});

describe("names", () => {
  it("tell two solids with one label apart", () => {
    const [p, q] = [["@1:clip", "@1:boss"], ["@2:clip", "@1:boss"]];
    const m = motion({
      first: { pair: p, profile: PLUG_PROFILE, at: 1.78 },
      limiting: { pair: q, profile: LID_PROFILE, at: 10, mm: 0 },
      others: [],
    });
    const d = draw(doc(m), { "@1:clip": "clip", "@2:clip": "clip" });
    expect(d.words).toContain("tightest pair: 2:clip / boss");
    expect(d.words).toContain("first violation: 1:clip / boss");
  });
  it("say whose bound is drawn when another pair has none", () => {
    const m = motion();
    m.pairs![0] = { ...m.pairs![0], evaluated: false, bound_mm: undefined };
    m.tracks.sampled = m.tracks.sampled.filter((s) => s.pair_id !== "pairs[0]");
    m.curve!.coverage = { ...m.curve!.coverage!, evaluated: 2 };
    const d = draw(doc(m));
    expect(d.words).toContain("guaranteed at least");
    expect(d.words).not.toMatch(/margin/i);
  });
});

describe("separate searches (lift-off, rotation)", () => {
  it("are single poses, not a curve", () => {
    const m = motion({ first: null });
    delete m.pairs;
    m.tracks.sampled = [
      { value: 0.5, distance_mm: 0.4, pair: LID, stage: "clear", source: "checker_evaluated", json_path: "r.clear.closest" },
      { value: 6, distance_mm: 1, pair: LID, stage: "swing", source: "checker_evaluated", json_path: "r.swing.closest" },
    ] as Motion["tracks"]["sampled"];
    m.curve = {
      role: "limiting", available: false, pair: LID, stage: "clear",
      reason: { code: "not_a_profile", message: "the result records one closest pose per stage, not a curve" }, json_path: "r.clear.closest",
    } as Motion["curve"];
    delete m.tracks.envelope;
    delete m.tracks.envelope_pair;
    const s = chart.sampledSeries(m);
    expect(s.map((x) => x.points.length)).toEqual([1, 1]);
    const d = draw(doc(m));
    expect(d.dots.length).toBe(2);
    expect(d.html).not.toMatch(/<path d="M[^"]*L[^"]*" fill="none" stroke="#cfd6de"/);
    expect(d.words).toContain("tightest pair: lid / boss (clear)");
  });
});

it("the identity of a series is the checker's row, not the names", () => {
  const m = motion({ first: { pair: PLUG, profile: PLUG_PROFILE, at: 1.78 }, limiting: { pair: PLUG, profile: LID_PROFILE, at: 10, mm: 0 }, others: [] });
  // two rows with the same two names (the same part twice in one compound): the fixture merges equal pairs, so split them
  m.pairs = [{ ...m.pairs![0], id: "pairs[0]", roles: ["first_violation"] }, { ...m.pairs![0], id: "pairs[1]", roles: ["limiting"] }];
  m.tracks.sampled = [...PLUG_PROFILE.map((p) => [p, "pairs[0]"] as const), ...LID_PROFILE.map((p) => [p, "pairs[1]"] as const)].map(
    ([p, id]) => ({ value: p[0], distance_mm: p[1], pair: PLUG, pair_id: id, source: "checker_evaluated", ...(p[1] > LIMIT ? { upper_bound: true } : {}) }),
  ) as Motion["tracks"]["sampled"];
  m.first_failure!.pair_id = "pairs[0]";
  m.limiting!.pair_id = m.worst!.pair_id = m.curve!.pair_id = "pairs[1]";
  const s = chart.sampledSeries(m);
  expect(s.map((x) => [x.key, x.limiting, x.first])).toEqual([["pairs[1]", true, false], ["pairs[0]", false, true]]);
  expect(s[0].points).toEqual(LID_PROFILE.filter((p) => p[1] <= LIMIT));
});
