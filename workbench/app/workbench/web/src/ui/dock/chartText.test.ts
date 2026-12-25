/** Phase 17: the words of the clearance plot. Every line names its pair; a bound is never written as a measurement. */
import { describe, expect, it } from "vitest";
import { doc, LID, LID_PROFILE, motion, PLUG } from "../../test/motionFixture";
import { limitingView, nearestPose, sampledSeries } from "./chartData";
import { boundTip, caption, poseText } from "./chartText";

const name = (k: string) => k.replace(/^@1:/, "");

describe("caption", () => {
  it("names the limiting pair, and the first failure's when it is another one", () => {
    const m = motion();
    expect(caption(m, limitingView(m), name)).toEqual({
      limiting: "tightest pair: lid / boss",
      note: null,
      first: "first violation: plug / boss",
    });
  });
  it("does not repeat one pair", () => {
    const m = motion({ first: { pair: LID, profile: LID_PROFILE, at: 9.7 } });
    expect(caption(m, limitingView(m), name).first).toBeNull();
  });
  it("gives the reason when there is no curve, and none at all when the result names no pair", () => {
    const m = motion();
    m.curve = { ...m.curve!, available: false, reason: { code: "all_pairs_pruned", message: "every pair is clear by bounding box" }, envelope: undefined, pair: undefined };
    expect(caption(m, limitingView(m), name)).toMatchObject({
      limiting: "tightest pair: none",
      note: "guaranteed gap unavailable: every pair is clear by bounding box",
    });
  });
  it("says when the record does not support what it certifies", () => {
    const m = motion();
    m.certificate = { complete: false, why: ["the result lists 1 of the 2 pairs it checked"] };
    expect(caption(m, limitingView(m), name).note).toBe("nothing is guaranteed: the result lists 1 of the 2 pairs it checked");
    m.certificate = { complete: true, why: [] };
    expect(caption(m, limitingView(m), name).note).toBeNull();
  });
  it("names the scenario of a first failure that is not the nominal geometry", () => {
    const m = motion();
    m.first_failure!.scenario = { text: "seat height +0.4 mm" } as never;
    expect(caption(m, limitingView(m), name).first).toBe("first violation: plug / boss (seat height +0.4 mm)");
  });
});

describe("bound and poses", () => {
  it("the bound is one pair's, and says what it does not cover", () => {
    const m = motion();
    const tip = boundTip(m, limitingView(m), name);
    expect(tip).toContain("Certified lower bound of lid / boss only");
    expect(tip).toContain("nothing about the other 2 pairs");
    expect(tip).toContain("JSON: r.pairs[2]");
  });
  it("says that it is drawn below the recorded values, which are rounded", () => {
    const m = motion();
    expect(boundTip(m, limitingView(m), name)).not.toContain("is drawn");
    m.curve = { ...m.curve!, lowered_mm: 1e-6 };
    expect(boundTip(m, limitingView(m), name)).toContain(
      "It is drawn 0.000001 mm below the recorded values: what the 6 decimals of the result and the geometry kernel can hide.",
    );
  });
  it("says why it ends before the stroke does, and why its least value is not shown", () => {
    const m = motion();
    m.curve = { ...m.curve!, partial: true, covers: [0, 0.506], partial_note: "the checker records stations with 6 decimals", bound_withheld: "states no certified bound" };
    const tip = boundTip(m, limitingView(m), name);
    expect(tip).toContain("from 0.000 mm to 0.506 mm only: the checker records stations with 6 decimals.");
    expect(tip).toContain("is not shown: it states no certified bound.");
    m.curve = { ...m.curve!, partial_note: undefined };
    expect(boundTip(m, limitingView(m), name)).toContain("only: the search ended early.");
  });
  it("an upper bound is read out as more than the exact limit", () => {
    const m = motion();
    const s = sampledSeries(m).find((x) => x.limiting)!;
    const pose = nearestPose(s, 5.1)!;
    expect(pose).toEqual({ value: 5, mm: 5, above: true });
    expect(poseText(m, s, pose, name)).toBe(
      "sampled at s = 5.000 mm: more than 1.305 mm (5.000 mm is an upper bound) (lid / boss) — not a proof",
    );
  });
  it("a probe is read out as a probe", () => {
    const m = motion();
    const s = { ...sampledSeries(m)[0], pair: PLUG };
    expect(poseText(m, s, { value: 1, mm: 0.6, above: false }, name, "probe")).toBe("probe at s = 1.000 mm: 0.600 mm (plug / boss) — not a proof");
  });
});

it("the fixture is a document the app reads", () => expect(doc().motions[0].curve?.available).toBe(true));
