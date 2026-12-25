/** Assembly tree flattening and filtering (pure; tested in treeModel.test.ts). */
import type { TreeNode } from "../../contract";

export interface FlatRow {
  node: TreeNode;
  depth: number;
  hasChildren: boolean;
  expanded: boolean;
}

/** Ids expanded by default: the root and its first level of children. */
export function defaultExpanded(root: TreeNode, levels = 2): Set<string> {
  const out = new Set<string>();
  const walk = (n: TreeNode, d: number) => {
    if (d >= levels) return;
    out.add(n.id);
    for (const c of n.children) walk(c, d + 1);
  };
  walk(root, 0);
  return out;
}

function matches(n: TreeNode, q: string): boolean {
  return (
    (n.label ?? "").toLowerCase().includes(q) ||
    (n.selector ?? "").toLowerCase().includes(q) ||
    (n.path ?? "").toLowerCase().includes(q) ||
    (n.solids ?? []).some((k) => k.toLowerCase().includes(q))
  );
}

/**
 * Visible rows. Without a query: rows under expanded nodes. With a query: every matching node plus its ancestors,
 * fully expanded. The root (the file, or the container of several files) is the first row.
 */
export function flattenTree(root: TreeNode, expanded: Set<string>, query: string): FlatRow[] {
  const q = query.trim().toLowerCase();
  const out: FlatRow[] = [];
  const keep = new Map<string, boolean>();
  const mark = (n: TreeNode): boolean => {
    let any = !!q && matches(n, q);
    for (const c of n.children) if (mark(c)) any = true;
    keep.set(n.id, any);
    return any;
  };
  if (q) mark(root);
  const walk = (n: TreeNode, depth: number) => {
    if (q && !keep.get(n.id)) return;
    const hasChildren = n.children.length > 0;
    const isOpen = q ? true : expanded.has(n.id);
    out.push({ node: n, depth, hasChildren, expanded: isOpen });
    if (hasChildren && isOpen) for (const c of n.children) walk(c, depth + 1);
  };
  // one file needs no container around it
  walk(root.children.length === 1 && root.children[0].kind === "file" ? root.children[0] : root, 0);
  return out;
}

/** Ancestor ids of the nodes containing any of `keys` (to reveal a viewer selection). */
export function ancestorsOf(root: TreeNode, keys: Set<string>): Set<string> {
  const out = new Set<string>();
  const walk = (n: TreeNode, chain: string[]): boolean => {
    let hit = n.kind === "part" && n.solids.some((k) => keys.has(k));
    for (const c of n.children) if (walk(c, [...chain, n.id])) hit = true;
    if (hit) for (const a of chain) out.add(a);
    return hit;
  };
  walk(root, []);
  return out;
}

export function countNodes(root: TreeNode): number {
  let n = 1;
  for (const c of root.children) n += countNodes(c);
  return n;
}
