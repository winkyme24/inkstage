import type { OutlineData, TreeNode } from "../outline/outline-data";
import type { OutlineSelection } from "../outline/selection";

export function outlineIndex(tree: OutlineData) {
  const index = new Map<string, TreeNode>();
  function visit(nodes: TreeNode[]) {
    for (const node of nodes) {
      index.set(node.id, node);
      visit(node.children);
    }
  }
  visit(tree.tree);
  visit(tree.unplaced);
  return index;
}

export function selectionFromRun(
  anchor: Record<string, unknown>,
): OutlineSelection {
  const id = (value: unknown) => (typeof value === "string" ? value : null);
  if (typeof anchor.node_id === "string")
    return { kind: "node", nodeId: anchor.node_id };
  if ("parent_id" in anchor || "after_id" in anchor || "before_id" in anchor) {
    return {
      kind: "span",
      parentId: id(anchor.parent_id),
      afterId: id(anchor.after_id),
      beforeId: id(anchor.before_id),
    };
  }
  return { kind: "outline" };
}

export function selectionContext(
  selection: OutlineSelection,
  tree: OutlineData,
  index = outlineIndex(tree),
) {
  if (selection.kind === "outline") return [];
  if (selection.kind === "node") {
    const node = index.get(selection.nodeId);
    return node ? [node] : [];
  }
  const before = selection.beforeId ? index.get(selection.beforeId) : undefined;
  const after = selection.afterId ? index.get(selection.afterId) : undefined;
  const siblings = selection.parentId
    ? (index.get(selection.parentId)?.children ?? [])
    : tree.tree;
  const from = after ? siblings.indexOf(after) + 1 : 0;
  const to = before ? siblings.indexOf(before) : siblings.length;
  const gap = siblings.slice(from, to).find((node) => node.state === "open");
  return [after, gap, before].filter((node) => node !== undefined);
}
