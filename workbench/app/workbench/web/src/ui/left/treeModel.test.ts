import { describe, expect, it } from "vitest";
import type { TreeNode } from "../../contract";
import { ancestorsOf, defaultExpanded, flattenTree } from "./treeModel";

const n = (id: string, kind: TreeNode["kind"], children: TreeNode[] = [], solids: string[] = []): TreeNode => ({
  id,
  label: id,
  path: id,
  slot: 1,
  kind,
  selector: id,
  children,
  solids: solids.length ? solids : children.flatMap((c) => c.solids),
});

const root = n("enclosure.step", "file", [
  n("frame", "part", [], ["@1:frame"]),
  n("door_asm", "assembly", [n("door", "part", [], ["@1:door"]), n("knob", "part", [], ["@1:door_asm/knob"])]),
]);

describe("tree", () => {
  it("expands the root and its children by default", () => {
    const rows = flattenTree(root, defaultExpanded(root), "");
    expect(rows.map((r) => r.node.id)).toEqual(["enclosure.step", "frame", "door_asm", "door", "knob"]);
    expect(rows[2].hasChildren).toBe(true);
    expect(rows[2].expanded).toBe(true);
    const closed = flattenTree(root, defaultExpanded(root, 1), "");
    expect(closed.map((r) => r.node.id)).toEqual(["enclosure.step", "frame", "door_asm"]);
  });
  it("filters to matches and their ancestors", () => {
    const rows = flattenTree(root, new Set(), "knob");
    expect(rows.map((r) => [r.node.id, r.depth])).toEqual([
      ["enclosure.step", 0],
      ["door_asm", 1],
      ["knob", 2],
    ]);
  });
  it("finds ancestors of selected solids", () => {
    expect([...ancestorsOf(root, new Set(["@1:door_asm/knob"]))].sort()).toEqual(["door_asm", "enclosure.step"]);
  });
});
