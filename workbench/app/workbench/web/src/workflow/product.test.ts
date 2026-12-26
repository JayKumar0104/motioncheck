import { describe, expect, it } from "vitest";
import {
  checkCount,
  destinationText,
  detailLines,
  displayPath,
  distinctDecimals,
  fmtBoardXY,
  fmtEvidence,
  fmtTogether,
  nextConnection,
  sectionAxis,
} from "./product";
import { MINUS } from "../format";

describe("distinguishing digits", () => {
  it("never prints a threshold and a different measured value as equal", () => {
    expect(fmtTogether([0.2, 0.199999], "mm")).toEqual(["0.200000 mm", "0.199999 mm"]);
    const [a, b] = fmtTogether([0.2, 0.19996], "mm");
    expect(a).not.toBe(b);
    expect(a).toBe("0.20000 mm");
    expect(b).toBe("0.19996 mm");
  });
  it("uses the same decimals for every value of one quantity", () => {
    expect(fmtTogether([61.6, -42, 0])).toEqual(["61.600", `${MINUS}42.000`, "0.000"]);
    expect(distinctDecimals([0.8, 0.798078, 0.758579])).toEqual({ decimals: 3, tied: false });
    expect(distinctDecimals([0.2, 0.200001])).toEqual({ decimals: 6, tied: false });
    expect(distinctDecimals([0.2, 0.20000004])).toEqual({ decimals: 3, tied: true });
    // actual, required and what is to spare: the last two are equal but for the arithmetic, and no digit tells them apart (seen in a walk: "0.200000 mm")
    expect(fmtTogether([0.2, 0.1, 0.2 - 0.1 - 1e-12], "mm")).toEqual(["0.200 mm", "0.100 mm", "0.100 mm"]);
    expect(fmtTogether([0.2, 0.1, 0.2 - 0.1 - 1e-12, 0.199999], "mm")).toEqual(["0.200000 mm", "0.100000 mm", "0.100000 mm", "0.199999 mm"]);
  });
  it("formats ECAD board coordinates with axes, decimals and unit", () => {
    expect(fmtBoardXY([61.6, -42.0, 0.0])).toBe(`X 61.600 · Y ${MINUS}42.000 · Z 0.000 mm`);
    expect(fmtBoardXY([5.6, -4])).toBe(`X 5.600 · Y ${MINUS}4.000 mm`);
    expect(fmtBoardXY(null)).toBeNull();
    expect(fmtBoardXY(["a", 1])).toBeNull();
  });
  it("formats measured values against their limit in one unit group", () => {
    const r = fmtEvidence(
      [
        { name: "value_mm", value: 0.200001, unit: "mm" },
        { name: "implicated source triangles", value: 12, unit: "count" },
      ],
      { value: 0.2, unit: "mm" },
    );
    expect(r.measured[0]).toEqual({ name: "value", text: "0.200001 mm" });
    expect(r.limit).toBe("0.200000 mm");
    expect(r.measured[0].text).not.toBe(r.limit);
    expect(r.measured[1].text).toBe("12");
    expect(fmtEvidence([{ name: "distance_mm", value: 0, unit: null }]).measured[0]).toEqual({
      name: "distance",
      text: "0.000 mm",
    });
  });
});

describe("ECAD detail prints its reason once", () => {
  it("drops a reason or explanation that repeats the title or another reason", () => {
    const t = "board vs base";
    const w = "the board touches base without shared volume (a support or a stop)";
    expect(detailLines(t, w, [`${w} (contact)`])).toEqual({ reasons: [`${w} (contact)`], what: null });
    expect(detailLines("C2: nothing within 3.2 mm", "no obstacle within 3.2 mm (exact lower bound)", [
      "no obstacle within 3.2 mm (exact lower bound) (clear)",
      "no obstacle within 3.2 mm (exact lower bound) (clear)",
    ]).reasons).toHaveLength(1);
    expect(detailLines("outline edge 1", "outline edge 1", [])).toEqual({ reasons: [], what: null });
    expect(detailLines("A", "B happened", ["C"])).toEqual({ reasons: ["C"], what: "B happened" });
  });
});

describe("section axis follows the located parts", () => {
  it("keeps a witness gap in the plane", () => {
    // gap along Z between two points: the cut must contain Z, so its normal is X or Y, never Z
    expect(sectionAxis([[0, 0, 0], [0, 0, 5]], [[-1, -20, 0, 1, 20, 5]])).toBe(0);
    // gap along X with a small Y offset: normal is Z (the pair differs least along Z)
    expect(sectionAxis([[0, 0, 0], [3, 0.5, 0]])).toBe(2);
  });
  it("separates two located boxes in the plane", () => {
    // module above a clip (separated along Z), both thin along Y: normal Y
    expect(sectionAxis([], [[0, 0, 10, 20, 4, 20], [0, 0, 0, 20, 4, 8]])).toBe(1);
    // side by side along X, thin along Z: normal Z
    expect(sectionAxis([], [[0, 0, 0, 10, 10, 2], [12, 0, 0, 20, 10, 2]])).toBe(2);
  });
  it("is not always Y", () => {
    const seen = new Set([
      sectionAxis([[0, 0, 0], [0, 0, 5]], [[-1, -20, 0, 1, 20, 5]]),
      sectionAxis([], [[0, 0, 10, 20, 4, 20], [0, 0, 0, 20, 4, 8]]),
      sectionAxis([], [[0, 0, 0, 10, 10, 2], [12, 0, 0, 20, 10, 2]]),
    ]);
    expect(seen.size).toBe(3);
    expect(sectionAxis()).toBe(2);
    expect(sectionAxis([], [[0, 0, 0, 1, 30, 30]])).toBe(0);
  });
});

describe("display text", () => {
  it("shows the home folder as ~", () => {
    expect(displayPath("/home/someone/.motioncheck-app/projects/x", "/home/someone")).toBe(
      "~/.motioncheck-app/projects/x",
    );
    expect(displayPath("/home/someone2/x", "/home/someone")).toBe("/home/someone2/x");
    expect(displayPath("/tmp/a", null)).toBe("/tmp/a");
  });
  it("counts procedure operations as checks", () => {
    expect(checkCount({ requirements: [], procedures: [{ operations: [{}, {}] }] })).toBe(2);
    expect(checkCount({ requirements: [{}], procedures: [] })).toBe(1);
    expect(checkCount(null)).toBe(0);
  });
});

describe("reconnect", () => {
  it("tells a lost connection from a restarted server", () => {
    expect(nextConnection(100, { ok: false, code: "network" })).toBe("lost");
    expect(nextConnection(100, { ok: true, startedAt: 100 })).toBe("ok");
    expect(nextConnection(100, { ok: true, startedAt: 200 })).toBe("restarted");
    expect(nextConnection(100, { ok: false, code: "bad_token" })).toBe("restarted");
    expect(nextConnection(null, { ok: true, startedAt: 5 })).toBe("ok");
  });
});

describe("pre-run destination", () => {
  const base = { out: "/p/results/x.json", folder: "/p/results", will_create: [], writable: true, reasons: [] };
  it("says what the server found, with the reason when refused", () => {
    expect(destinationText({ ...base, ok: true, folder_exists: true }).text).toMatch(/exists · writable/);
    expect(destinationText({ ...base, ok: true, folder_exists: false, will_create: ["/p/results"] }).text).toMatch(
      /will be created/,
    );
    const r = destinationText({
      ...base,
      ok: false,
      folder_exists: true,
      writable: false,
      reasons: [{ code: "not_writable", message: "The results folder /p/results exists but this account cannot write it" }],
    });
    expect(r.ok).toBe(false);
    expect(r.text).toMatch(/cannot write/);
    expect(destinationText(null).ok).toBeNull();
    expect(destinationText(null, "HTTP 500").ok).toBe(false);
  });
});

import { freshness, geometryBinding, liveWording, sameAsk, utcStamp, FRESH_MS } from "./product";

describe("geometry binding (rc2: new run, old geometry)", () => {
  const A = "a".repeat(64), B = "b".repeat(64);
  const model = (sha: string, path = "/w/cartridge_revA.step") => ({ model_id: "m", files: [{ slot: 1, path, sha256: sha }] });
  const input = (sha: string, file = "/w/cartridge_revA.step") => [{ slot: 1, file, sha256: sha }];
  it("refuses a same-path file whose bytes were replaced in place", () => {
    const b = geometryBinding(model(A), input(B));
    expect(b.ok).toBe(false);
    expect(b.reason).toMatch(/not this result's input/);
    expect(geometryBinding(model(B), input(B)).ok).toBe(true);
  });
  it("requires the path too for results produced here, digest-only (labelled) for foreign ones", () => {
    expect(geometryBinding(model(A, "/x/other.step"), input(A)).ok).toBe(false);
    const f = geometryBinding(model(A, "/x/other.step"), input(A), false);
    expect(f).toEqual({ ok: true, reason: null, byDigestOnly: true });
    expect(geometryBinding(model(A, "/x/other.step"), input(B), false).ok).toBe(false);
  });
  it("refuses unknown digests, missing or extra slots, and no model", () => {
    expect(geometryBinding(model(A), [{ slot: 1, file: "/w/cartridge_revA.step", sha256: null }]).ok).toBe(false);
    expect(geometryBinding(model(A), [{ slot: 2, file: "/w/x.step", sha256: A }]).ok).toBe(false);
    expect(geometryBinding({ files: [...model(A).files, { slot: 2, path: "/w/y.step", sha256: B }] }, input(A)).ok).toBe(false);
    expect(geometryBinding(null, input(A)).ok).toBe(false);
    expect(geometryBinding(model(A), []).ok).toBe(false);
  });
  it("discards replies asked for another model, result, motion or pose", () => {
    const ask = { modelId: "mA", doc: "/r/A.json", motion: "extract", value: 10.15625 };
    expect(sameAsk(ask, { ...ask })).toBe(true);
    expect(sameAsk(ask, { ...ask, modelId: "mB" })).toBe(false);
    expect(sameAsk(ask, { ...ask, doc: "/r/B.json" })).toBe(false);
    expect(sameAsk(ask, { ...ask, value: 1.78 })).toBe(false);
    expect(sameAsk({ ...ask, modelId: null }, { ...ask, modelId: null })).toBe(false);
  });
});

describe("freshness of a live claim (rc2: stale PASS on a healthy connection)", () => {
  it("is live only while recently confirmed", () => {
    expect(freshness("current", 1000, 1000 + FRESH_MS - 1)).toBe("live");
    expect(freshness("current", 1000, 1000 + FRESH_MS + 1)).toBe("unconfirmed");
    expect(freshness("current", undefined, 5)).toBe("unconfirmed");
    expect(freshness("revision", 1000, 1000)).toBe("not-current");
  });
});

describe("Phase 16 (W2): the live view's claim is dated", () => {
  const T = Date.UTC(2026, 11, 21, 4, 40, 0);
  it("says 'verified current at <time>' only while live on a working connection", () => {
    expect(utcStamp(T)).toBe("2026-12-21 04:40:00Z");
    expect(liveWording("current", T, T, "ok", T + 1000)).toBe("verified current at 2026-12-21 04:40:00Z by this Workbench");
  });
  it("says 'not re-verified since <last confirmation>' for a stale tab, a lost connection or a failed refresh", () => {
    expect(liveWording("current", T, T, "ok", T + FRESH_MS + 1)).toBe("not re-verified since 2026-12-21 04:40:00Z");
    expect(liveWording("current", T, T, "lost", T + 1)).toBe("not re-verified since 2026-12-21 04:40:00Z");
    expect(liveWording("unavailable", T + 9000, T, "ok", T + 9000)).toBe("not re-verified since 2026-12-21 04:40:00Z");
    expect(liveWording("unavailable", T, undefined, "lost", T)).toBe("not verified current by this Workbench yet");
    expect(liveWording("current", T, T, "restarted", T)).toMatch(/^not re-verified since /);
  });
  it("never says current for a result that is not current", () => {
    expect(liveWording("revision", T, T, "ok", T)).toBeNull();
    expect(liveWording("imported", T, undefined, "ok", T)).toBeNull();
  });
});

import { asRecordedDoc, asRecordedText, homeText, RECORDED_FIX, setServerHome, shellPath } from "./product";

describe("no verified-fix claim on screen (QA F10)", () => {
  it("rewrites checker wording, keeps negations and identifiers", () => {
    expect(asRecordedText("1 verified fix(es), 0 new failures")).toBe(`1 ${RECORDED_FIX}, 0 new failures`);
    expect(asRecordedText("VERIFIED FIX gap")).toBe(`${RECORDED_FIX} gap`);
    expect(asRecordedText("this is not a verified fix")).toBe("this is not a verified fix");
    expect(asRecordedText("1 recorded fix(es): fit; 1 fix(es) as recorded (not verified)")).toBe(`1 ${RECORDED_FIX}: fit; 1 ${RECORDED_FIX}`);
    const doc = {
      comparison: { headline: "1 verified fix(es)", verified_fixes: ["fit/lower"], rows: [{ id: "fit/lower", resolution: "verified_fix", note: "verified fix: clip trimmed" }] } as Record<string, unknown>,
      findings: [{ id: "F1", headline: "VERIFIED FIX gap", reasons: [{ code: "verified_fix", message: "a verified fix" }] }],
      source: { path: "/r/verified_fix.json", sha256: "x" },
    };
    const out = asRecordedDoc(doc);
    const shown = JSON.stringify([out.findings[0].headline, out.findings[0].reasons[0].message]);
    expect(shown).not.toMatch(/verified fix/i);
    // audit of rc2, W1: of a comparison only verdicts, numbers and names are left (compared.test.ts); no word about a fix at all, not even as a code
    expect(JSON.stringify(out.comparison)).not.toMatch(/fix/i);
    expect((out.comparison.rows as { id: string }[]).map((r) => r.id)).toEqual(["fit/lower"]);
    expect(out.findings[0].reasons[0].code).toBe("verified_fix");
    expect(out.source.path).toBe("/r/verified_fix.json");
  });
});

describe("home-relative text on screen (QA F8)", () => {
  it("shows the home folder as ~ anywhere in a line, display only", () => {
    setServerHome("/scratch/home");
    expect(homeText("Opened a working copy in /scratch/home/.motioncheck-workbench-preview/projects/x.")).toBe(
      "Opened a working copy in ~/.motioncheck-workbench-preview/projects/x.",
    );
    expect(homeText('"/scratch/home/Applications/MotionCheck Workbench/app/bin/motioncheck" project check')).toBe(
      '"~/Applications/MotionCheck Workbench/app/bin/motioncheck" project check',
    );
    expect(homeText("cwd /scratch/home")).toBe("cwd ~");
    expect(homeText("/scratch/homework/x")).toBe("/scratch/homework/x");
    setServerHome(null);
    expect(homeText("/scratch/home/x")).toBe("/scratch/home/x");
  });
  it("a path in a command can be typed as it stands: ~ outside of the quotes, quotes only where they are needed", () => {
    setServerHome("/scratch/home");
    expect(shellPath("/scratch/home/lamp/results/a-1.json")).toBe("~/lamp/results/a-1.json");
    expect(shellPath("/scratch/home/MotionCheck Projects/one/a.json")).toBe("~/'MotionCheck Projects/one/a.json'");
    expect(shellPath("/work/it's $HOME/a.json")).toBe("'/work/it'\\''s $HOME/a.json'");
    expect(shellPath("/work/a.json")).toBe("/work/a.json");
    for (const odd of ["/w/a;b", "/w/a(1)", "/w/é", "/w/a*b", "/w/#a", "/w/a&b"]) expect(shellPath(odd)).toBe(`'${odd}'`);
    setServerHome(null);
  });
});

import { measurePair } from "../store/logic";

describe("measure at pose uses the pair of the event shown (rc2)", () => {
  const m = {
    moving: ["@1:connector", "@1:shield_can"],
    first_failure: { value: 1.783752, pair: ["@1:connector", "@1:latch_boss"] },
    worst: { value: 10.00061, pair: ["@1:shield_can", "@1:latch_boss"] },
  } as unknown as Parameters<typeof measurePair>[1];
  const keys = new Set(["@1:connector", "@1:shield_can", "@1:latch_boss"]);
  it("measures the pair of the recorded event nearest the shown pose", () => {
    expect(measurePair(null, m, keys, 10.00061)).toEqual(["@1:shield_can", "@1:latch_boss"]);
    expect(measurePair(null, m, keys, 10.15625)).toEqual(["@1:shield_can", "@1:latch_boss"]);
    expect(measurePair(null, m, keys, 1.783752)).toEqual(["@1:connector", "@1:latch_boss"]);
    expect(measurePair(null, m, keys, 5)).toEqual(["@1:connector", "@1:latch_boss"]);
    expect(measurePair(null, m, keys)).toEqual(["@1:connector", "@1:latch_boss"]);
  });
});

import { badgeBinding } from "./product";

describe("badge shows both bindings when the viewer shows other geometry (rc3)", () => {
  const result = { path: "/p/cartridge-1/results/20261220T1-motioncheck.json", project: "cartridge" };
  it("names the result and the viewed model, with a tag that survives truncation", () => {
    const b = badgeBinding({ files: ["/x/ecad/enclosure.step"] }, false, result);
    expect(b).not.toBeNull();
    expect(b!.forText).toBe("for cartridge · 20261220T1-motioncheck.json");
    expect(b!.viewing).toBe("viewing enclosure.step");
    expect(b!.tag).toBe("other geometry");
    expect(b!.tip).toMatch(/not this result's geometry/);
  });
  it("clears when the result's own geometry is shown, or nothing is loaded", () => {
    expect(badgeBinding({ files: ["/p/cartridge-1/cartridge_revA.step"] }, true, result)).toBeNull();
    expect(badgeBinding(null, false, result)).toBeNull();
    expect(badgeBinding({ files: [] }, false, result)).toBeNull();
    expect(badgeBinding({ files: ["/a.step"] }, false, null)).toBeNull();
  });
  it("joins several files and works without a project name", () => {
    expect(badgeBinding({ files: ["/a/x.step", "/a/y.stp"] }, false, { path: "/r/r.json" })!.viewing).toBe("viewing x.step + y.stp");
    expect(badgeBinding({ files: ["/a/x.step"] }, false, { path: "/r/r.json" })!.forText).toBe("for r.json");
  });
});
