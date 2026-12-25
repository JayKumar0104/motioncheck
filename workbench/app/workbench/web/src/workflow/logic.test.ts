import { describe, expect, it, vi, afterEach } from "vitest";
import {
  assess,
  canValidate,
  faceSelection,
  groupsFor,
  keyboard,
  label,
  phase,
  recordedFix,
  statuses,
  steps,
  validatedDiff,
  type Claim,
  type Issue,
  type Review,
} from "./logic";
import type { EvidenceDoc, SolidMesh } from "../contract";
import { client } from "./api";
import { historical, refreshClaim } from "./claims";
import { acceptReview, runModule, useFlow } from "./modules";
import { decide, previewRun, usePreflight } from "./preflight";

const claim: Claim = {
  schema: "motioncheck.workbench-claim/1",
  generation: 1,
  path: "result",
  project: { requested: "A" },
  origin: "run",
  current: true,
  credit: true,
  reasons: [],
  status: "current",
  sha256: "abc",
};
const check = (override: Partial<Claim>) => assess({ ...claim, ...override }, "result", "abc", 1, "A");
afterEach(() => vi.restoreAllMocks());
describe("display authority", () => {
  it.each(statuses)("spells out %s", (status) => {
    expect(label(check({ status, current: status === "current" }))).toBe(status.replaceAll("_", " "));
  });
  it("withholds current while pending, on disk replacement, on project switches and on invalid claims", () => {
    expect(historical()).toBe("PENDING");
    expect(check({ sha256: "def" }).status).toBe("changed_on_disk");
    for (const c of [
      { project: { requested: "B" } },
      { current: false },
      { generation: 2 },
      { origin: "imported" },
      { schema: "bad" },
      { sha256: "" },
    ])
      expect(check(c).status).toBe("unavailable");
    // Phase 19 (lead, first user): the word "fix" itself is gone; it is still said to be recorded and never to be verified
    expect(recordedFix).toBe("Fail to pass, as recorded");
    expect(recordedFix).not.toMatch(/fix|verified/i);
  });
  it("drops older replies and clears the last claim before refresh, including failed refresh", async () => {
    let release!: (value: Claim) => void;
    const doc = { source: { path: "result", sha256: "abc" } } as EvidenceDoc;
    const seen: string[] = [];
    vi.spyOn(client, "claim")
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            release = resolve;
          }),
      )
      .mockRejectedValueOnce(Error("offline"));
    const refresh = () => refreshClaim(doc, "A", (s) => seen.push(label(s.assessment)));
    const first = refresh();
    await refresh();
    release(claim);
    await first;
    expect(seen).toEqual(["pending", "pending", "unavailable"]);
  });
});
describe("guided progress", () => {
  it("starts empty and preserves partial coverage at zero items", () => {
    expect(steps(false, "idle", 0, 0)).toEqual(["open", "idle", "waiting", "review", "ready", "optional"]);
    expect(steps(true, phase("autoscan", "complete", 5), 0, 2, "stale", true)).toEqual([
      "loaded",
      "partial",
      "partial",
      "2 saved",
      "stale",
      "override",
    ]);
  });
  it.each(["cancelled", "complete", "error", "done", "running"])("exit 5 overrides %s for AutoScan", (status) => {
    expect(phase("autoscan", status, 5)).toBe("partial");
    expect(phase("ecad", status, 5)).not.toBe("partial");
  });
  it("even missing review output cannot hide exit 5", async () => {
    vi.spyOn(client, "start").mockResolvedValue({ state: "cancelled", exit_code: 5 });
    await runModule("autoscan", "x", { files: ["x"] });
    expect(useFlow.getState().runs.autoscan.phase).toBe("partial");
  });
  it.each(["error", "cancelled", "unavailable"])("exposes %s with reason", async (state) => {
    vi.spyOn(client, "start").mockResolvedValue({ state, reason: "adapter detail" });
    await runModule("ecad", "x", { project: "x" });
    expect(useFlow.getState().runs.ecad).toMatchObject({ phase: state, message: "adapter detail" });
  });
  it("rejects an inappropriate module authority", () => {
    expect(() =>
      acceptReview("autoscan", {
        schema: "motioncheck.workbench-module-review/1",
        module: { name: "autoscan" },
        authority: "verdict",
      } as Review),
    ).toThrow();
  });
  it("does not submit until output path is reviewed", async () => {
    const decision = previewRun({ kind: "project_check", project: "/scratch/a.toml" });
    expect(usePreflight.getState().pending?.req.out).toMatch(/^\/scratch\/results\/.+-motioncheck.json$/);
    decide(false);
    expect(await decision).toBe(false);
  });
});
describe("proposal review", () => {
  it("requires explicit unique known ids and a written reason", () => {
    for (const ids of [[], ["unknown"], ["A", "A"], [""]]) expect(canValidate(ids, ["A"], "intent")).toBe(false);
    expect(canValidate(["A"], ["A", "A"], "intent")).toBe(false);
    expect(canValidate(["A"], ["A"], "   ")).toBe(false);
    expect(canValidate(["A"], ["A"], "clearance needed")).toBe(true);
  });
  it("rejects absent diff, refusals, and ambiguous save outcomes", () => {
    expect(() => validatedDiff({ draft: "value" })).toThrow();
    expect(() => validatedDiff({ diff: "x", refusals: ["read only"] })).toThrow(/read only/);
    expect(() => validatedDiff({ ok: true }, true)).toThrow(/unconfirmed/);
    expect(validatedDiff({ diff: "+ value" })).toBe("+ value");
  });
});
describe("navigation", () => {
  it("groups dense findings without losing unmapped IDs and searches by part", () => {
    const items = Array.from(
      { length: 807 },
      (_, i) =>
        ({
          id: String(i),
          where: { solids: ["part-" + i] },
          check: "hole",
          priority: i < 2 ? "P1" : "P2",
        }) as Issue,
    );
    const groups = [{ id: "group", title: "Housing", finding_ids: ["0", "1"] }];
    const buckets = groupsFor(items, groups, "");
    expect(buckets.map((x) => x.items.length)).toEqual([2, 805]);
    expect(groupsFor(items, groups, "PART-806")[0].items).toEqual([items[806]]);
    expect(groupsFor(items, groups, "Housing")[0].items).toHaveLength(2);
  });
  it("Escape returns to list, then clears search, then closes", () => {
    expect(keyboard("Escape", true, "abc")).toBe("back");
    expect(keyboard("Escape", false, "abc")).toBe("clear");
    expect(keyboard("Escape", false, "")).toBe("close");
    expect(keyboard("Enter", true, "abc")).toBeUndefined();
  });
  it("maps a single exact face, rejects ambiguous or missing mappings", () => {
    const mesh = {
      key: "A",
      indices: new Uint32Array(3),
      faces: [{ face_index: 1, start: 0, count: 3 }],
    } as SolidMesh;
    expect(faceSelection({ solids: ["A"], faces: [1] }, [mesh])?.faces).toEqual([{ solid: "A", face_index: 1 }]);
    expect(faceSelection({ solids: ["A", "B"], faces: [1] }, [mesh])).toBeNull();
    expect(faceSelection({ solids: ["A"], faces: [2] }, [mesh])).toBeNull();
    expect(
      faceSelection({ solids: ["A"], faces: [1] }, [{ ...mesh, faces: [...mesh.faces, ...mesh.faces] }]),
    ).toBeNull();
  });
});

import { buildTransform, witnesses } from "./geometry";
import { apply } from "../poses";
import type { Motion } from "../contract";
describe("geometry binding", () => {
  it("keeps first and limiting points and distances in their own records", () => {
    const m = { kind: "translation", param: { unit: "mm", min: 0, max: 20 } } as Motion;
    const first = {
      kind: "first",
      event_id: "a",
      member_a: "can",
      member_b: "lid",
      points: [
        [1, 0, 0],
        [1.5, 0, 0],
      ],
      pose: { s_mm: 17 },
      distance_mm: 0.5,
    };
    const worst = {
      ...first,
      kind: "limiting",
      event_id: "b",
      pose: { s_mm: 19 },
      points: [
        [2, 0, 0],
        [2, 0, 0],
      ],
      distance_mm: 0,
    };
    const events = witnesses(
      [first, worst, { ...first, points: null }, { ...worst, pose: {} }, { ...worst, distance_mm: null }],
      m,
    );
    expect(events.map((x) => [x.kind, x.distance_mm, x.value, x.points[0][0]])).toEqual([
      ["first", 0.5, 17, 1],
      ["limiting", 0, 19, 2],
    ]);
  });
  it("rotates a part into build coordinates and rejects invalid frames", () => {
    const pose = {
      name: "+X",
      frame: [
        [0, 1, 0],
        [0, 0, 1],
        [1, 0, 0],
      ],
      low: [0, 0, 10],
      size: [4, 6, 8],
    } as const;
    expect(
      apply(
        buildTransform({
          name: pose.name,
          frame: [
            [0, 1, 0],
            [0, 0, 1],
            [1, 0, 0],
          ],
          low: [...pose.low],
          size: [...pose.size],
        })!,
        [10, 2, 3],
      ),
    ).toEqual([0, 0, 0]);
    expect(
      buildTransform({
        name: "bad",
        frame: [
          [0, 1, 0],
          [0, 1, 0],
          [1, 0, 0],
        ],
        low: [0, 0, 0],
        size: [1, 1, 1],
      }),
    ).toBeNull();
  });
});
describe("job transitions", () => {
  it("keeps a partial review when the outer job and document disagree", async () => {
    const review = {
      schema: "motioncheck.workbench-module-review/1",
      module: { name: "autoscan" },
      authority: "advisory",
      status: "complete",
      inputs: [],
      groups: [],
      findings: [],
      coverage: { checked: 0 },
    } as unknown as Review;
    vi.spyOn(client, "start").mockResolvedValue({ state: "done", exit_code: 5, review });
    await runModule("autoscan", "input", { files: ["part.step"] });
    expect(useFlow.getState().runs.autoscan).toMatchObject({ phase: "partial", review });
  });
  it("supports cancellation while a module job is running", async () => {
    vi.useFakeTimers();
    try {
      vi.spyOn(client, "start").mockResolvedValue({ state: "running", job_id: "scan" });
      const cancel = vi.spyOn(client, "cancel").mockResolvedValue({ state: "cancelled" });
      const task = runModule("autoscan", "input", { files: ["part.step"] });
      await vi.advanceTimersByTimeAsync(0);
      await useFlow.getState().runs.autoscan.cancel?.();
      await vi.advanceTimersByTimeAsync(650);
      await task;
      expect(cancel).toHaveBeenCalledWith("scan");
      expect(useFlow.getState().runs.autoscan.phase).toBe("cancelled");
    } finally {
      vi.useRealTimers();
    }
  });
});

import { groupsFor as __groupsFor, priorityLabel as __priorityLabel } from "./logic";
import { describe as __describe, expect as __expect, it as __it } from "vitest";
__describe("Phase 14 integration: numeric module priorities", () => {
  __it("renders adapter integers as P1..P4 and sorts them numerically", () => {
    __expect(__priorityLabel(1)).toBe("P1");
    __expect(__priorityLabel("3")).toBe("P3");
    __expect(__priorityLabel("P2")).toBe("P2");
    __expect(__priorityLabel(undefined)).toBe("");
    const items = [{ id: "b", check: "C05", priority: 3 }, { id: "a", check: "C04", priority: 1 }] as never[];
    const g = __groupsFor(items, [{ id: "g", title: "Group", priority: 1, finding_ids: ["a"] }] as never[], "");
    __expect(g.map((x) => x.priority)).toEqual(["P1", "P3"]);
  });
});

import { diffText as __diffText } from "./logic";
__describe("Phase 14 integration: readable confirmation diffs", () => {
  __it("renders each file's unified diff with real line breaks", () => {
    const t = __diffText({ project: "--- a (now)\n+++ a (draft)\n+x = 1\n" });
    __expect(t).toBe("# project\n--- a (now)\n+++ a (draft)\n+x = 1\n");
    __expect(t.includes("\\n")).toBe(false);
  });
});

import { incompleteEvents as __incomplete, witnesses as __witnesses } from "./geometry";
__describe("Phase 14 integration: first event vs limiting case (rc6 W4)", () => {
  const motion = { kind: "translation", param: { min: 0, max: 76, unit: "mm" } } as never;
  const events = [
    { event_id: "first", kind: "first", member_a: "fuse", member_b: "bridge", pose: { s_mm: 17.040161 }, bracket_mm: [17.039585, 17.040161] },
    { event_id: "lim", kind: "limiting", member_a: "can", member_b: "bridge", pose: { s_mm: 43.000488 }, points: [[38, -9, 16.2], [38, -9, 16.2]], distance_mm: 0 },
  ];
  __it("draws only the complete event and lists the first event without a dimension", () => {
    __expect(__witnesses(events, motion).map((e) => e.event_id)).toEqual(["lim"]);
    const inc = __incomplete(events, motion);
    __expect(inc.map((e) => e.event_id)).toEqual(["first"]);
    __expect((inc[0] as { value?: number }).value).toBe(17.040161);
  });
});

describe("Phase 14 visual review fixes", () => {
  it("F1: a module outcome object renders as its word, never as [object Object]", async () => {
    const { outcomeText, outcomeReasons } = await import("./logic");
    expect(outcomeText({ value: "FAIL", scope: "module_specific", reasons: ["USB 0.2916 > 0.25"] })).toBe("FAIL");
    expect(outcomeText("PASS")).toBe("PASS");
    expect(outcomeText({ scope: "x" })).toBe("");
    expect(outcomeText(null)).toBe("");
    expect(outcomeReasons({ value: "FAIL", reasons: ["a", { b: 1 }] })).toEqual(["a", JSON.stringify({ b: 1 }, null, 2)]);
    expect(outcomeReasons("FAIL")).toEqual([]);
  });
  it("F12: an unbound claim keeps its own status and reasons", async () => {
    const { assess } = await import("./logic");
    const c = {
      schema: "motioncheck.workbench-claim/1",
      generation: 3,
      path: "/r.json",
      sha256: "ab",
      status: "unbound",
      current: false,
      origin: "run",
      reasons: [{ code: "no_project", message: "no project is selected" }],
    };
    const a = assess(c as never, "/r.json", "ab", 3, null);
    expect(a.status).toBe("unbound");
    expect(a.reasons).toEqual(["no project is selected"]);
  });
  it("F17: progress lines never show a verdict word before the run's verdict", async () => {
    const { progressText } = await import("./logic");
    expect(progressText("plug_shell vs housing: PASS, lowest 0.8750 mm")).toBe("Checking plug_shell vs housing…");
    expect(progressText("requirement R1: FAIL")).not.toMatch(/PASS|FAIL/);
    expect(progressText(undefined)).toBe("");
  });
});

describe("Phase 14 visual recheck fixes", () => {
  const info = {
    files: [
      { slot: 1, sha256: "enc" },
      { slot: 2, sha256: "other" },
    ],
    solids: [
      { key: "@1:base", slot: 1, path: "base", node_path: "field_node_enclosure/base" },
      { key: "@1:lid", slot: 1, path: "lid", node_path: "field_node_enclosure/lid" },
      { key: "@2:base", slot: 2, path: "base", node_path: "other/base" },
    ],
  };
  const inputs = [
    { role: "board", sha256: "pcb" },
    { role: "enclosure", sha256: "enc" },
  ];
  it("N1: ECAD names map to the loaded enclosure's solids only when unique and the file is the review's", async () => {
    const { ecadWhere } = await import("./logic");
    expect(ecadWhere({ solids: ["field_node_enclosure/base"] }, inputs, info).solids).toEqual(["@1:base"]);
    expect(ecadWhere({ solids: ["field_node_enclosure/base", "field_node_enclosure/lid"] }, inputs, info).solids).toEqual([
      "@1:base",
      "@1:lid",
    ]);
    // not the review's enclosure file: unchanged (overlay withheld)
    expect(ecadWhere({ solids: ["field_node_enclosure/base"] }, [{ role: "enclosure", sha256: "zzz" }], info).solids).toEqual([
      "field_node_enclosure/base",
    ]);
    // one unknown name leaves the whole selection unchanged
    expect(ecadWhere({ solids: ["field_node_enclosure/base", "x/nope"] }, inputs, info).solids).toEqual([
      "field_node_enclosure/base",
      "x/nope",
    ]);
    // two matching solids in the review's files: ambiguous, unchanged
    const twice = { ...info, files: [...info.files, { slot: 3, sha256: "enc" }], solids: [...info.solids, { key: "@3:base", slot: 3, path: "base", node_path: "field_node_enclosure/base" }] };
    expect(ecadWhere({ solids: ["field_node_enclosure/base"] }, inputs, twice).solids).toEqual(["field_node_enclosure/base"]);
    expect(ecadWhere({ solids: ["field_node_enclosure/base"] }, inputs, null).solids).toEqual(["field_node_enclosure/base"]);
  });
  it("N4: reason records read as their message", async () => {
    const { outcomeReasons } = await import("./logic");
    expect(outcomeReasons({ value: "FAIL", reasons: [{ code: "too_close", message: "USB 0.2916 > 0.25" }] })).toEqual([
      "USB 0.2916 > 0.25 (too_close)",
    ]);
  });
});

import { otherCad } from "./logic";
it("a review without a STEP file in the view says which file to open, and does not ask for a new run (test set C, 23)", () => {
  const inputs = [{ path: "/w/c_e3.kicad_pcb" }, { path: "/w/c_e3.step" }];
  expect(otherCad(inputs, true)).toBe("No STEP file is open. These results are of c_e3.step; open it to see the places.");
  expect(otherCad([...inputs, { path: "/w/case.STP" }], true)).toBe("No STEP file is open. These results are of c_e3.step and case.STP; open them to see the places.");
  expect(otherCad([], true)).toBe("No STEP file is open, so the places cannot be shown.");
  expect(otherCad(inputs, true, "c_e3.step")).toMatch(/^c_e3\.step is still being read/);
  expect(otherCad(inputs, false)).toBe("Inputs differ from the displayed CAD. Reload matching inputs and rerun."); // another file is there
});
