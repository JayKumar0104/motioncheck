/** Phase 18: the decisions behind the first run (journey.ts). */
import { describe, expect, it } from "vitest";
import type { Finding } from "../contract";
import { cutThrough, draftState, explain, facesExtent, firstToOpen, innerParts, moduleRemedy, proposalValues, stageText, startSample } from "./journey";

const f = (id: string, verdict: string, kind = "clearance", aspect = "nominal") => ({ id, verdict, kind, aspect }) as unknown as Finding;

describe("the finding that opens after a run", () => {
  it("is the failing operation, not the procedure that sums it up", () => {
    const all = [f("p", "FAIL", "procedure", "procedure"), f("op", "FAIL", "move", "operation"), f("r", "PASS")];
    expect(firstToOpen(all)?.id).toBe("op");
  });
  it("is a failure before something that was not decided, and an error before both", () => {
    expect(firstToOpen([f("i", "INCONCLUSIVE"), f("x", "FAIL")])?.id).toBe("x");
    expect(firstToOpen([f("x", "FAIL"), f("e", "ERROR")])?.id).toBe("e");
  });
  it("keeps the order of the result between equals, and is nothing when all passed", () => {
    expect(firstToOpen([f("a", "FAIL"), f("b", "FAIL")])?.id).toBe("a");
    expect(firstToOpen([f("a", "PASS"), f("n", "NOT_RUN")])).toBeNull();
    expect(firstToOpen([])).toBeNull();
  });
});

describe("the words for a running check", () => {
  it.each([
    [undefined, "Starting the checker"],
    ["$ ~/app/bin/motioncheck project check a.toml", "Starting the checker"],
    ["# the checker writes its result into a pipe held by the Workbench: an inherited descriptor (12)", "Starting the checker"],
    ["loading 1 input(s): a = cartridge_revA.step", "Loading the STEP files"],
    ["[service/extract] move in state assembled", "Checking service/extract"],
    ["# the checker is done. The same check runs once more, with every distance", "Second run: proving the distances of curved parts"],
    ["# second run: 0 of 847 distances were measured again", "Writing the result"],
  ])("%s", (line, words) => expect(stageText(line)).toBe(words));
  it("says no verdict and leaves other lines to the caller", () => {
    expect(stageText("sled vs housing: PASS, lowest 0.5030 mm")).toBe("");
    expect(stageText("[keepout] clearance @1:window vs @1:bezel: PASS")).toBe("Checking keepout");
  });
});

describe("an error for a person", () => {
  it("names the file once and says what to do", () => {
    const e = explain("cannot load /h/x.step: /h/x.step holds no shape at all (an empty STEP export)", "bad_request");
    expect(e.what).toBe("the file holds no shape at all (an empty STEP export)");
    expect(e.todo).toMatch(/Export the assembly .* again/);
  });
  it("adds no second advice to a message that has its own", () => {
    const m = "cannot load /h/x.step: it has bodies that are a mesh without exact surfaces (part), which nothing can measure: export every body as a boundary-representation solid";
    expect(explain(m)).toEqual({ what: m.replace("cannot load /h/x.step: ", ""), todo: null });
  });
  it("shows an unknown error as it is, without advice", () => {
    expect(explain("the draft changed since you reviewed it")).toEqual({ what: "the draft changed since you reviewed it", todo: null });
  });
});

describe("a missing optional module", () => {
  it("names the remedy and what still works", () => {
    const m = moduleRemedy("autoscan", "MC_MODULES_ROOT is not set: the module sources are configured explicitly");
    expect(m.todo).toContain("The files of AutoScan are not in this Workbench folder");
    expect(m.todo).toContain("Unzip the whole Workbench again");
    expect(m.rest).toContain("work without it");
  });
  it("tells changed files from missing ones, and guesses nothing else", () => {
    expect(moduleRemedy("ecad", "module source differs from the pin (pinned 0123, found 4567)").todo).toContain("not those of this release");
    expect(moduleRemedy("ecad", "the pin file lists no ecad files").todo).toContain("are not in this Workbench folder");
    expect(moduleRemedy("printability", "the CAD interpreter /x/python is not an executable file").todo).toBeNull();
  });
});

describe("an unsaved form after a reload", () => {
  const doc = { path: "/p/a.toml", sha256: "1", checks: [{ ref: "requirement:keepout" }] };
  const d = { project: "/p/a.toml", sha256: "1", replace: "requirement:keepout", spec: { id: "keepout" }, id: "keepout" };
  it("is opened again only for its own project and check", () => {
    expect(draftState(d, doc)).toBe("same");
    expect(draftState({ ...d, replace: null }, doc)).toBe("same");
    expect(draftState(d, { ...doc, path: "/p/b.toml" })).toBe("none");
    expect(draftState({ ...d, replace: "requirement:gone" }, doc)).toBe("gone");
    expect(draftState(null, doc)).toBe("none");
  });
  it("says when the project file changed meanwhile", () => expect(draftState(d, { ...doc, sha256: "2" })).toBe("changed"));
});

it("a proposal shows its values, units and sources, and no −0", () => {
  expect(
    proposalValues({
      id: "P-1",
      fields: {
        min_clearance_mm: { value: 0.3, unit: "mm", source: "profile:screening" },
        direction: { value: [1, -0, -0], unit: "unit vector", source: "inferred" },
        empty: { value: null },
      },
    }),
  ).toEqual([
    { name: "minimum clearance", value: "0.3 mm", source: "profile:screening" },
    { name: "direction", value: "[1, 0, 0]", source: "inferred" },
  ]);
  expect(proposalValues({ id: "P-2" })).toEqual([]);
});

it("the first sample has a project to check", () => {
  const s = (id: string, project: string | null, kind = "move") => ({ id, kind, files: { project } });
  expect(startSample([s("a", "/a"), s("cartridge", "/c")])?.id).toBe("cartridge");
  expect(startSample([s("stack", "/s", "stacks"), s("n", null), s("a", "/a")])?.id).toBe("a");
  expect(startSample(null)).toBeNull();
});

describe("the cut through a located point", () => {
  // two made-up parts whose closest point is at an end of both: one ends at x = 60 and y = 28, the other begins at y = 28
  const connector = [45, 20, 10, 60, 28, 26.6], rib = [50, 28, 26.8, 80, 32, 30], at = [60, 28, 26.7];
  it("takes a normal along which both parts are there, and goes into them", () => {
    expect(cutThrough(at, 1, [connector, rib])).toEqual({ axis: 0, offset: 59.98 });
  });
  it("keeps the preferred normal when it shows both, and a point inside them", () => {
    expect(cutThrough([55, 28, 26.7], 0, [connector, rib])).toEqual({ axis: 0, offset: 55 });
  });
  it("keeps the normal the user has chosen and then cuts at least one part", () => {
    expect(cutThrough(at, 1, [connector, rib], 1)).toEqual({ axis: 1, offset: 27.98 });
  });
  it("stays at the point when it is not at these parts, or nothing is known", () => {
    expect(cutThrough([70, 5, 5], 2, [connector])).toEqual({ axis: 2, offset: 5 });
    expect(cutThrough(at, 2, [])).toEqual({ axis: 2, offset: 26.7 });
  });
  it("reads the extent of faces from the display mesh", () => {
    const mesh = {
      positions: new Float32Array([0, 0, 0, 1, 0, 0, 0, 2, 0, 9, 9, 9]),
      indices: new Uint32Array([0, 1, 2, 3, 3, 3]),
      faces: [{ face_index: 1, start: 0, count: 3 }, { face_index: 2, start: 3, count: 3 }],
    };
    expect(facesExtent(mesh as never, [1])).toEqual([0, 0, 0, 1, 2, 0]);
    expect(facesExtent(mesh as never, [7])).toBeNull();
  });
});

it("the largest of the located parts is the see-through one", () => {
  const info = { solids: [{ key: "lid", bbox_mm: [0, 0, 28, 90, 60, 32] }, { key: "connector", bbox_mm: [45, 20, 10, 60, 28, 26.6] }] };
  expect(innerParts(["connector", "lid"], info)).toEqual(["connector"]);
  expect(innerParts(["lid"], info)).toEqual(["lid"]);
});
