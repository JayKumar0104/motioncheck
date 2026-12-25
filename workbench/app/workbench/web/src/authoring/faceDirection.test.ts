// lane H (review12) D14: a direction taken from a picked plane follows the stroke and the moving part; it is never
// left in the orientation of an earlier stroke (the order-dependence false PASS of re-check 2).
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { blankSpec } from "./forms";
import { updateSpec, useAuthoring, type EditorState } from "./store";

vi.mock("../store", async (orig) => ({ ...(await orig<typeof import("../store")>()), toast: () => {} }));

function editor(): EditorState {
  const spec = blankSpec("move", []);
  spec.parts.moving = [{ solid: "@1:cartridge" }];
  return {
    on: { form: 1, path: "/work/p.toml", sha256: "1", was: null }, // since N0 a form is open only beside the project that it belongs to
    spec, replace: null, dirty: false, preview: null, error: null, busy: false, saving: false, pick: null, t: 0,
    playing: false, showToml: false,
    // the guide's +Y end face (another part) was picked: outward normal +Y
    faceDirs: { direction: { n: [0, 1, 0], solid: "@1:guide", face_index: 7 } },
  };
}

const dir = () => useAuthoring.getState().editor!.spec.values.direction;

const doc = { path: "/work/p.toml", sha256: "1", checks: [], groups: [], parts: [], inputs: [], states: [], procedures: [] } as never;
beforeEach(() => useAuthoring.setState({ doc }));
afterEach(() => useAuthoring.setState({ editor: null, doc: null }));

describe("face-derived direction", () => {
  it("is reversed for an insertion and restored for a removal, in either order", () => {
    useAuthoring.setState({ editor: editor() });
    updateSpec((s) => void ((s.values.from_mm = -65), (s.values.to_mm = 0)));     // insertion: travel into the face
    expect(dir()).toEqual([0, -1, 0]);
    updateSpec((s) => void ((s.values.from_mm = 0), (s.values.to_mm = 65)));      // then removal: leave through it
    expect(dir()).toEqual([0, 1, 0]);
    updateSpec((s) => void ((s.values.from_mm = "-2.559055118 in"), (s.values.to_mm = "0 mm"))); // units parsed
    expect(dir()).toEqual([0, -1, 0]);
  });

  it("a face of the moving part keeps its outward normal", () => {
    const ed = editor();
    ed.faceDirs = { direction: { n: [0, 1, 0], solid: "@1:cartridge", face_index: 3 } };
    useAuthoring.setState({ editor: ed });
    updateSpec((s) => void ((s.values.from_mm = -65), (s.values.to_mm = 0)));
    expect(dir()).toEqual([0, 1, 0]);
  });

  it("a manual edit of the vector drops the link to the face", () => {
    useAuthoring.setState({ editor: editor() });
    updateSpec((s) => void (s.values.direction = [1, 0, 0]));
    updateSpec((s) => void ((s.values.from_mm = -65), (s.values.to_mm = 0)));
    expect(dir()).toEqual([1, 0, 0]);
    expect(useAuthoring.getState().editor!.faceDirs).toEqual({});
  });
});
